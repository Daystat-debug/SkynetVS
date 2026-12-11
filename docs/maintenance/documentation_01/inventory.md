# Инвентаризация и указатель доказательств

Срез — `6237f1368c5b337b261ba0fb979151cd113bd7f3`, публикация Lab перед документационным этапом. По `git ls-tree -r --name-only` отслеживались 1 836 файлов, включая 177 Markdown. В docs — 970 файлов: 15 архитектурных документов и 955 файлов maintenance (141 Markdown, остальные — в том числе первичные данные, патчи и драйверы). Числа описывают Git, без моделей и личных журналов на машине владельца. Старый inventory.tsv отражает более ранний снимок. [Историческая инвентаризация](../navigation_01/architecture.md)

## Где искать по вопросу

| Раздел нового слоя | Связь с исходными материалами | Как разрешать расхождение |
|---|---|---|
| [Контекст, состояние и очередь](../../project/README.md) | [main CS03](../client_server_03/main_publication.md), [источник Lab](../desktop_088/screenshot_positive/source.json), [сборка](../desktop_088/final_delivery/delivery.json), [выдача по HTTP](../desktop_088/publication/published.json) | Выбрать нужное пространство идентичности: ref, Git tree или SHA-256 байтов. |
| [Контракты компонентов](../../project/contracts.md) | [Голосовой маршрут](../desktop_088/architecture.md), [решения SCREENSHOT](../desktop_088/screenshot_consent/README.md), [пилот доставки](../client_server_01/contract.md), [Core V2](../../architecture/SKYNETVS_COGNITIVE_CORE_V2.md) | Для цели брать спецификацию; для поведения — точное дерево и испытание. |
| [Исследования](../../project/research.md) | [Диагностика M289](../m289_diagnostic/REPORT_RU.md), [перенос 0.12](../core_12/results.json), [реальный код 0.28](../core_28/audited_summary.json), [многошаговое объяснение 0.31](../core_31/scores.json) | Сохранять постановку и знаменатель, читать протокол рядом с результатом. |
| [Эксплуатация и обучение](../../project/operations.md) | [M154 workflow](../M154_Workflow.md), [Desk 0.8.7](../desktop_087/reproduce.md), [финальная приёмка](../desktop_088/final_delivery/README.md), [возврат к предыдущему каталогу](../desktop_088/publication/README.md) | Права берутся из текущего задания и AGENTS. Старый рецепт воспроизводит свой снимок. |

## Полки исходного среза

История поставок различает выпуск и наличие кандидата. Для Lab 0.8.3 сохранилась квитанция раздачи с предыдущей версией 0.6.3. Файл catalog.json в материалах 0.8.4 тоже фиксирует GET **0.8.3**; одного этого GET недостаточно, чтобы подтвердить публикацию 0.8.4. Для 0.8.5 есть проверенная база восстановления в квитанции выпуска 0.8.6. Затем раздача 0.8.7 и финальной 0.8.8 подтверждена собственными квитанциями. [Раздача 0.8.3](../desktop_083/publication/verification.json) · [Наблюдение из этапа 0.8.4](../desktop_08b/catalog.json) · [База 0.8.5 и раздача 0.8.6](../desktop_086_docker/publication/published.json) · [Раздача 0.8.7](../desktop_087_timeouts/publication/published.json) · [Раздача 0.8.8](../desktop_088/publication/published.json)

Корневой AGENTS остаётся владельцем правил работы. README сохраняет инструкции Runtime Refactor V1. project_inventory.md — прежний снимок структуры, со своим набором потребителей. Операторские инструкции у сервисов, инструментария и native-кандидатов остаются рядом с кодом. Список ниже покрывает исходные каталоги maintenance; вложенные повторные приёмки 0.8.8 перечислены отдельно. Количество файлов включает вложенные материалы. Для всего списка путей используйте `git ls-tree -r --name-only 6237f1368c5b337b261ba0fb979151cd113bd7f3 -- docs`.

### Навигация и миграции

| Каталог | Предмет исходного отчёта | Файлов |
|---|---|---:|
| [navigation_01](../navigation_01/README.md) | Navigation & Architecture 0.1 | 12 |
| [arch_migration_02](../arch_migration_02/README.md) | Architecture Migration 0.2 | 9 |

### Исследовательские серии

| Каталог | Предмет исходного отчёта | Файлов |
|---|---|---:|
| [core_01](../core_01/README.md) | Skynet Core 0.1. Исследование пути вызовов | 5 |
| [core_02](../core_02/README.md) | Skynet Core 0.2. Кто вызывает производителя поля | 7 |
| [core_03](../core_03/README.md) | Core 0.3. Как аргумент доходит до другой функции | 6 |
| [core_04](../core_04/README.md) | Cognitive Core 0.4 — от сообщения об ошибке до участка кода | 5 |
| [core_05](../core_05/README.md) | Cognitive Core 0.5 — при каких условиях достигается строка | 7 |
| [core_06](../core_06/README.md) | Cognitive Core 0.6. От входа до условия в исходниках | 5 |
| [core_07](../core_07/README.md) | Cognitive Core 0.7. Исследование по описанию поведения | 9 |
| [core_08](../core_08/README.md) | SkynetVS Cognitive Core 0.8 | 19 |
| [core_09](../core_09/README.md) | Cognitive Core 0.9. Какие доказательства нужны для ответа | 6 |
| [core_10](../core_10/README.md) | Cognitive Core 0.10. Учёт частей задачи | 8 |
| [core_11](../core_11/README.md) | Cognitive Core 0.11. Какие требования подтверждает полученный ответ | 5 |
| [core_12](../core_12/README.md) | Cognitive Core 0.12. Перенос опыта на новые задачи | 10 |
| [core_13](../core_13/README.md) | Cognitive Core 0.13. Привязка требований к объектам программы | 7 |
| [core_14](../core_14/README.md) | Cognitive Core 0.14. Привязка смысла запроса к доказательству | 7 |
| [core_15](../core_15/README.md) | Cognitive Core 0.15. Область действия запроса | 8 |
| [core_16](../core_16/README.md) | Cognitive Core 0.16. Планирование сбора доказательств | 7 |
| [core_17](../core_17/README.md) | Cognitive Core 0.17. Смысловая идентичность объекта | 12 |
| [core_18](../core_18/README.md) | Cognitive Core 0.18. Сопоставление описаний событий | 9 |
| [core_19](../core_19/README.md) | Cognitive Core 0.19. Обучение сопоставлению событий | 11 |
| [core_20](../core_20/README.md) | Cognitive Core 0.20. Перенос ролей и неизвестность свойства | 9 |
| [core_21](../core_21/README.md) | Cognitive Core 0.21 · что даёт одно уточнение | 8 |
| [core_22](../core_22/README.md) | Core 0.22 · что можно перенести из завершённого диалога | 12 |
| [core_23](../core_23/README.md) | Core 0.23 · когда применять приобретённое знание | 12 |
| [core_24](../core_24/README.md) | Core 0.24 · сохранение цели при пересмотре задачи | 14 |
| [core_25](../core_25/README.md) | Core 0.25 · что меняет свободная реплика пользователя | 9 |
| [core_26](../core_26/README.md) | Core 0.26 · исследование конкурирующих статических путей | 16 |
| [core_27](../core_27/README.md) | Cognitive Core 0.27 · что прошлое исследование даёт следующему | 18 |
| [core_28](../core_28/README.md) | Cognitive Core 0.28 · практическая проверка на коде SkynetVS | 20 |
| [core_29](../core_29/README.md) | Cognitive Core 0.29 · объяснение поведения по исходникам | 13 |
| [core_30](../core_30/README.md) | Cognitive Core 0.30 · От вопроса о поведении к связанным строкам кода | 14 |
| [core_31](../core_31/README.md) | Cognitive Core 0.31 · Многошаговое объяснение при известном предмете | 8 |

### Клиент, сервер и Desktop

| Каталог | Предмет исходного отчёта | Файлов |
|---|---|---:|
| [client_server_01](../client_server_01/README.md) | Диагностика SkynetVS на локальном сервере | 4 |
| [client_server_02](../client_server_02/README.md) | CS02. Влияние диагностической доставки на обработку команды | 4 |
| [client_server_03](../client_server_03/README.md) | CS03. Кандидат для интеграции локальной диагностики в main | 7 |
| [desktop_01](../desktop_01/README.md) | SkynetVS Desktop Preview 0.1 для Windows x64 | 9 |
| [desktop_02](../desktop_02/README.md) | SkynetVS Desktop Preview 0.2 для Windows x64 | 10 |
| [desktop_03](../desktop_03/README.md) | SkynetVS Desktop Preview 0.3 · Windows x64 | 15 |
| [desktop_04](../desktop_04/README.md) | SkynetVS Desktop Preview 0.4.0 · локальные обновления | 21 |
| [desktop_05](../desktop_05/README.md) | Desktop 0.5 · установка и восстановление | 20 |
| [desktop_06](../desktop_06/README.md) | SkynetVS Desktop 0.6 · кандидат Windows-установщика | 17 |
| [desktop_06_stability](../desktop_06_stability/README.md) | CHECKPOINT_SKYNET_DESKTOP_06_STABILITY | 24 |
| [desktop_07](../desktop_07/README.md) | CHECKPOINT_SKYNET_DESKTOP_07 | 10 |
| [desktop_083](../desktop_083/README.md) | Desktop Lab 0.8.3 · кандидат для приёмки | 30 |
| [desktop_085](../desktop_085/README.md) | SkynetVS Desktop Lab 0.8.5 | 42 |
| [desktop_086](../desktop_086/README.md) | CHECKPOINT_SKYNET_DESKTOP_086 | 18 |
| [desktop_086_docker](../desktop_086_docker/README.md) | Desktop Lab 0.8.6 в Docker | 6 |
| [desktop_087](../desktop_087/README.md) | CHECKPOINT_SKYNET_DESKTOP_087 | 23 |
| [desktop_087_timeouts](../desktop_087_timeouts/README.md) | CHECKPOINT_SKYNET_DESKTOP_087 — таймауты записи | 13 |
| [desktop_088](../desktop_088/README.md) | CHECKPOINT_SKYNET_DESKTOP_088 | 136 |
| [desktop_08a](../desktop_08a/README.md) | Desktop 0.8A · выбор русского голоса | 23 |
| [desktop_08a_settings](../desktop_08a_settings/README.md) | Desktop 0.8A · кандидат Lab 0.8.2 | 23 |
| [desktop_08b](../desktop_08b/README.md) | CHECKPOINT_SKYNET_DESKTOP_08B · Lab 0.8.4 | 29 |
| [desktop_install_fix](../desktop_install_fix/README.md) | CHECKPOINT_SKYNET_DESKTOP_INSTALL_FIX | 24 |

### Диагностика M289, читатели, адаптеры и передача результатов

| Каталог | Предмет исходного отчёта | Файлов |
|---|---|---:|
| [auto_reader](../auto_reader/README.md) | Вопросы по коду в режиме `--auto` | 4 |
| [change_review](../change_review/README.md) | Обзор сохранённых изменений относительно HEAD | 4 |
| [checkpoint_pilot](../checkpoint_pilot/README.md) | Карточка принятого checkpoint Core 0.28 · материалы к независимой приёмке | 12 |
| [code_reader](../code_reader/README.md) | Локальные вопросы по коду SkynetVS | 6 |
| [composed_reader](../composed_reader/README.md) | Составные вопросы по исходному коду | 4 |
| [core_tool_adapter](../core_tool_adapter/README.md) | Первый headless-адаптер Cognitive Core V2 | 4 |
| [data_flow](../data_flow/README.md) | Откуда приходит поле отчёта | 4 |
| [evidence_reader](../evidence_reader/README.md) | Объяснения с проверяемыми исходниками | 9 |
| [expanded_reader](../expanded_reader/README.md) | Пять исходников в статическом читателе SkynetVS | 4 |
| [explanation_quality](../explanation_quality/README.md) | Качество объяснений на достаточном контексте | 5 |
| [m289_answer_quality](../m289_answer_quality/REPORT_RU.md) | M289. Конечное качество ответов Cognitive Core V2 | 4 |
| [m289_diagnostic](../m289_diagnostic/REPORT_RU.md) | M289 · Диагностика русского explain_code | 7 |
| [m289_multifragment](../m289_multifragment/REPORT_RU.md) | M289. Доставка нескольких фрагментов кода | 3 |
| [m289_russian](../m289_russian/REPORT_RU.md) | M289. Естественные русские вопросы к исходному коду | 4 |
| [m289_scoped_retrieval](../m289_scoped_retrieval/REPORT_RU.md) | M289: разрешённая область до ранжирования | 3 |
| [module_entry_reader](../module_entry_reader/README.md) | Прямые вызовы в блоке запуска Python-модуля | 4 |
| [working_tree_reader](../working_tree_reader/README.md) | Cognitive Core читает сохранённый рабочий код | 5 |

Для 0.8.8 цепочка решений читается по порядку: [первичная проверка голоса и неоднозначности](../desktop_088/final_review/README.md), [первый кандидат защиты](../desktop_088/screenshot_review/README.md), [причина ложного исполнения](../desktop_088/screenshot_consent/README.md), [допуск исходников](../desktop_088/screenshot_positive/README.md), [точный EXE](../desktop_088/final_delivery/README.md), [публикация](../desktop_088/publication/README.md).

### Архитектурные источники

| Материал | Роль при чтении |
|---|---|
| [ARCHITECTURE_ROADMAP_V1](../../architecture/SKYNETVS_ARCHITECTURE_ROADMAP_V1.md) | История фаз и принятых изменений порядка, включая RC044 |
| [COGNITIVE_CORE_V2](../../architecture/SKYNETVS_COGNITIVE_CORE_V2.md) | Целевая модель компонентов, границы хоста и провайдера |
| [CORRECTION_EVIDENCE_ACTIVATION_V1](../../architecture/SKYNETVS_CORRECTION_EVIDENCE_ACTIVATION_V1.md) | Версионированный контракт доказательств, происхождения или активации |
| [CORRECTION_EVIDENCE_LEDGER_V1](../../architecture/SKYNETVS_CORRECTION_EVIDENCE_LEDGER_V1.md) | Версионированный контракт доказательств, происхождения или активации |
| [CORRECTION_EVIDENCE_REHEARSAL_V1](../../architecture/SKYNETVS_CORRECTION_EVIDENCE_REHEARSAL_V1.md) | Версионированный контракт доказательств, происхождения или активации |
| [CORRECTION_EVIDENCE_RUNTIME_V1](../../architecture/SKYNETVS_CORRECTION_EVIDENCE_RUNTIME_V1.md) | Версионированный контракт доказательств, происхождения или активации |
| [CORRECTION_PAIR_EVIDENCE_V1](../../architecture/SKYNETVS_CORRECTION_PAIR_EVIDENCE_V1.md) | Версионированный контракт доказательств, происхождения или активации |
| [CURRENT_STATE](../../architecture/SKYNETVS_CURRENT_STATE.md) | Датированная хроника решений и старых допусков |
| [LEARNING_EVENT_IDENTITY_V1](../../architecture/SKYNETVS_LEARNING_EVENT_IDENTITY_V1.md) | Версионированный контракт доказательств, происхождения или активации |
| [LEARNING_EVENT_PAYLOAD_AUDIT_V2](../../architecture/SKYNETVS_LEARNING_EVENT_PAYLOAD_AUDIT_V2.md) | Версионированный контракт доказательств, происхождения или активации |
| [LEARNING_HISTORY_SNAPSHOT_V1](../../architecture/SKYNETVS_LEARNING_HISTORY_SNAPSHOT_V1.md) | Версионированный контракт доказательств, происхождения или активации |
| [TRUSTED_PYTHON_RUNTIME_V1](../../architecture/SKYNETVS_TRUSTED_PYTHON_RUNTIME_V1.md) | Граница доверия конкретного runtime или опыта Sandbox; полномочия нового запуска устанавливаются отдельно |
| [WINDOWS_SANDBOX_ACTIVE_ATTESTATION_V1](../../architecture/SKYNETVS_WINDOWS_SANDBOX_ACTIVE_ATTESTATION_V1.md) | Граница доверия конкретного runtime или опыта Sandbox; полномочия нового запуска устанавливаются отдельно |
| [WINDOWS_SANDBOX_LIFECYCLE_ATTESTATION_V1](../../architecture/SKYNETVS_WINDOWS_SANDBOX_LIFECYCLE_ATTESTATION_V1.md) | Граница доверия конкретного runtime или опыта Sandbox; полномочия нового запуска устанавливаются отдельно |
| [WINDOWS_SANDBOX_SIGNED_BOUNDARY_ATTESTATION_V1](../../architecture/SKYNETVS_WINDOWS_SANDBOX_SIGNED_BOUNDARY_ATTESTATION_V1.md) | Граница доверия конкретного runtime или опыта Sandbox; полномочия нового запуска устанавливаются отдельно |

### Отдельные отчёты и документы вне docs

В корне maintenance — 34 отдельных файла. Семейства M154–M159 фиксируют workflow, следы наблюдений, исправления, восстановление истории и проверку кандидатов. План M289 описывает постановку, итог ищите в каталоге соответствующей серии. [Память исправлений](../M154_CorrectionMemoryReplay_Result.json) · [Активация](../M154_CorrectionEvidenceActivation_Result.json) · [Проверка поведения](../M157_PinnedBehaviorEvidence_Result.json) · [План диагностики](../M289_Explain_Code_Diagnostic_Plan.md)

За пределами docs — 21 Markdown-файл. Корневые и операторские документы: [AGENTS.md](https://github.com/Daystat-debug/SkynetVS/blob/6237f1368c5b337b261ba0fb979151cd113bd7f3/AGENTS.md), [README.md](../../../README.md), [project_inventory.md](https://github.com/Daystat-debug/SkynetVS/blob/069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba/project_inventory.md), [server/local/README.md](https://github.com/Daystat-debug/SkynetVS/blob/6237f1368c5b337b261ba0fb979151cd113bd7f3/server/local/README.md), [tools/README.md](../../../tools/README.md), [tools/m154_workflow/README_RU.md](../../../tools/m154_workflow/README_RU.md). Остальные лежат в native и относятся к конкретным версиям источника или к лабораторному свидетельству. [Образец миграционного ревью](../../../native/guard_start_candidate_v2/MIGRATION_REVIEW_RU.md).
