# Карта документации

Обязательное чтение при старте ограничено [AGENTS.md](../../AGENTS.md) и [состоянием проекта](README.md). Далее выбирать строку по задаче. Для изменения кода прочитать фактический контракт, реализацию, тест и соответствующую часть целевой архитектуры. Первичные отчёты открывать по спорному утверждению, переносу или повторению опыта.

## Кто владеет фактом

| Факт | Единственный актуальный источник | Когда обновлять |
|---|---|---|
| Полномочия агента и неизменные рабочие правила | [AGENTS.md](../../AGENTS.md), с учётом текущего поручения | Изменились границы работы |
| Активная ветка, состояние, ограничение, следующий результат | [Вводная](README.md) | Каждая передача этапа, блокировка, приёмка |
| Наблюдаемое поведение и интерфейсы | [Контракты](contracts.md) | Изменение кода, достижимости или границы обещания |
| Как собирать, проверять и восстанавливать | [Операции](operations.md) | Изменение воспроизводимой процедуры или поставки |
| Зачем нужен компонент, целевые типы и инварианты | [Архитектура](../architecture/target/README.md) и документ соответствующего домена | Изменение проекта решения. Причину и альтернативу записать в [решениях](../architecture/target/decisions.md) |
| Зависимости, пороги и откат этапов | [План](transition.md) | Согласованное изменение до заморозки измерения |
| Установленные исследовательские границы | [Исследования](research.md) | Появился вердикт с указанием снимка |
| Отложенная идея владельца | [Backlog](backlog.md) | Поступление или изменение статуса идеи |
| Точный SHA, протокол, рубрика, первичные данные, ограничения, вердикт | Отдельный каталог `docs/maintenance/<этап>`, например [A0](../maintenance/architecture_v2_01/README.md) | Новые доказательства отдельной записью со ссылкой на исходные |

Версия A0 наследует исторические договорённости в Git. Архитектурные файлы прежних фаз вне `target` и протоколы прошлых этапов описывают свои снимки. [История прежнего плана](../architecture/SKYNETVS_ARCHITECTURE_ROADMAP_V1.md) · [История исследований](https://github.com/Daystat-debug/SkynetVS/blob/bbd952d9ad15e7c6a5d47d9151f13591260549bc/docs/project/research.md). Не исправлять задним числом измеренные данные и критерии. Ошибку оформить дополнением с причиной и влиянием на вердикт. Общие факты не копировать в карточки. Для другой ветки указывать постоянную ссылку с полным SHA.

## Куда идти из задачи

| Область | Проект решения | Вход в код | Первая проверка существующего поведения |
|---|---|---|---|
| Стенд, контрольные повторы и инвентаризация | [Маршруты](../maintenance/architecture_a1/routes.md) | [Проигрыватель](../../tools/architecture_a1/replay.py) · [Граница](../../tools/architecture_a1/boundary.py) | [Сверка A1](../../tools/architecture_a1/check.py) · [Отрицательные контроли](../../tools/architecture_a1/test_evidence.py) |
| Изолированный таймер A2 | [Исполнение](../architecture/target/execution.md) | [Сборка](../../skynet_v2/host.py) · [Координатор](../../skynet_v2/coordinator.py) · [Журнал](../../skynet_v2/journal.py) | [Сверка A2](../../tools/architecture_a2/check.py) · [Отказ старого маршрута](../../tools/architecture_a2/controls.py) |
| Микрофон, собственная речь, окно команды | [Голос](../architecture/target/language.md) | [Фразы](../../modules/phrase_event_processor.py) | [События](../../tools/eval_phrase_event_processor.py) · [STT](../../tools/eval_stt_lifecycle.py) · [TTS](../../tools/eval_tts_runtime.py) |
| Обобщение A3 | [Отчёт](../maintenance/a3_transfer/README.md) · [Решение](../maintenance/a3_transfer/next.md) | [Модели](../../tools/a3_transfer/models.py) · [Связи](../../tools/a3_binding/binding.py) · [Покрытие](../../tools/a3_coverage/coverage.py) | [Сверка](../maintenance/a3_transfer/review.md) · [Подсчёт](../../tools/a3_transfer/audit.py) |
| Контекст A3 | [Отчёт](../maintenance/a3_context/README.md) · [Передача](../maintenance/a3_context/review.md) | [Выбор](../../skynet_context/decide.py) · [Допуск](../../skynet_context/scope.py) · [Вето](../../skynet_context/license.py) | [Сбор и сверка](../../tools/a3_context/run.py) · [Контроли](../../tools/a3_context/tests.py) · [Матрица](../../tools/a3_context_audit/cross.py) |
| Кандидат 3cf7f43 | [Отчёт](../maintenance/a3_final/README.md) · [Передача](../maintenance/a3_final/review.md) | [Выбор](../../skynet_nlu/decode.py) · [Политика](../../skynet_nlu/policy.py) · [Обучение](../../tools/a3_final/study.py) | [Сбор](../../tools/a3_final/collect_final.py) · [Сверка](../../tools/a3_final/check_final.py) · [Отсечка](../../tools/a3_review/threshold.py) |
| Малый опыт композиции A3 | [Целевой разбор](../architecture/target/language-revision.md) · [Протокол](../maintenance/architecture_a3r/protocol.md) | [Кандидаты](../../skynet_v2/composition/propose.py) · [Политика](../../skynet_v2/composition/policy.py) · [Обучение](../../skynet_v2/composition/learning.py) | [Проверка](../../tools/architecture_a3r/check.py) · [Доказательства](../maintenance/architecture_a3r/README.md) |
| Текстовый эксперимент A3.1 | [Разбор](../architecture/target/language.md) · [Протокол](../maintenance/architecture_a3/protocol.md) | [Кандидаты](../../skynet_v2/semantics.py) · [Выбор](../../skynet_v2/interpret.py) · [Обучение](../../tools/architecture_a3/trial.py) | [Сверка](../../tools/architecture_a3/check.py) · [Для рецензента](../maintenance/architecture_a3/review.md) |
| Семантика, корпус и обучение Desktop | [Язык](../architecture/target/language.md) | [NLU](../../modules/nlu.py) · [Обучение](../../train/train_nlu.py) | [Корпус](../../tools/eval_nlu.py) · [Риски](../../tools/eval_nlu_risk_guard.py) · [Целый маршрут](../../tools/eval_command_processor.py) |
| Решение, исполнение, результат | [Эффекты](../architecture/target/execution.md) | [Решение](../../modules/command_decision.py) · [Итог](../../modules/command_outcome.py) | [Граница](../../tools/eval_action_execution_boundary.py) · [Таймер](../../tools/eval_timer_action_runtime.py) |
| Долгие задачи | [Доставка](../architecture/target/execution.md) | [Сервис](../../modules/reminder_service.py) · [Хранилище](../../modules/reminder_repository.py) | [Напоминания](../../tools/eval_reminder_service.py) |
| Исправления и персонализация | [Память](../architecture/target/knowledge.md) | [Свидетельства](../../modules/learning/correction_pair_evidence.py) | [Пары](../../tools/eval_correction_pair_evidence.py) |
| Чат и исследовательский Core | [Вывод](../architecture/target/knowledge.md) | [Процесс чата](../../desktop/cognitive/worker.py) · [Профиль](../../desktop/cognitive/profile.json) | [Проверка поставки](https://github.com/Daystat-debug/SkynetVS/blob/bbd952d9ad15e7c6a5d47d9151f13591260549bc/docs/maintenance/desktop_089/verify.py) · [Первичные потоки 0.55](https://github.com/Daystat-debug/SkynetVS/blob/bbd952d9ad15e7c6a5d47d9151f13591260549bc/docs/maintenance/core_55_independent_v2/README.md) |

Существующая проверка может покрывать только старый контракт или падать на базе. До запуска проверить дерево, назначение и побочные эффекты. Новый тест для изменённого контракта добавлять рядом, сохранять контроль прежнего поведения. Для новых входов и переносов обновлять карту навигации и реестр миграций.

## Готовность изменения и передача

В одном checkpoint с реализацией исправить затронутые источники на месте. В отчёте указать затронутые границы, изменение возможности, ограничения, решение, контроль и откат. Если раздел не затронут, не переписывать его для отчётности. Проверить относительные ссылки, доступность исторических объектов, навигацию по задаче, состав diff и отсутствие личных данных. При расхождении обещания с кодом сузить обещание до наблюдаемого результата.

Следующему чату оставить одну короткую запись во вводной с этапом, статусом, ссылкой на отчёт, открытым риском и следующим результатом. Точный SHA кандидата брать из Git и указывать после публикации в передаче, затем в отдельной записи приёмки. Не подставлять в коммит его собственный будущий SHA. Различать «предложено», «реализовано в ветке», «измерено», «принято» и «выпущено». Никакой из этих статусов автоматически не разрешает следующий выпуск.
