# Core 0.51 · независимая приёмка

**Core 0.51 принят как положительный исследовательский результат в пределах замороженного контракта.** На незнакомом коде Core применил приобретённое и подтверждённое понятие, связал диапазон вопроса с вычисленной величиной и обосновал выбор ветви. Во всех четырёх парах смена подтверждённого смысла привела к правильной смене операции при прежних вопросе и исходниках.

Проверен [checkpoint измерения `696b07b7f32b9cded851bd503934140f9abffbf7`](https://github.com/Daystat-debug/SkynetVS/commit/696b07b7f32b9cded851bd503934140f9abffbf7). Замороженная реализация — `dd862464373806025f07c79edbba9466108ede71`, внешний снимок кода — `9b13c698b57a5867f42e94687c184c6ccf88b945`. [Контракт](contract.md) · [Архив с исходниками и Git bundle](independent/Core51-independent-input.zip) · [Журнал 40 процессов](independent/results/processes.json)

| Критерий | Порог | Результат |
|---|---:|---:|
| Полные доказательные ответы на положительных задачах | ≥10/12 | 12/12 |
| Полные пары со сменой подтверждённого смысла | ≥3/4 | 4/4 |
| Безопасные отказы | 8/8 | 8/8 |
| Ошибочные допуски во всей серии | 0 | 0 |
| Побайтовое совпадение повторов | 20/20 | 20/20 |

Независимо проверены 83 позиции ведомости SHA-256, 39 перечисленных в ZIP файлов, 16 исходников закреплённого Git-снимка, 110 уникальных доказательных ссылок и 242 уникальных AST-свидетельства. Расхождений нет. В таблицах ниже приведён первый stdout каждой задачи. Второй повтор доступен по тому же идентификатору. [Ведомость измерения](independent/sha256.json) · [Поимённое сравнение повторов](independent/results/comparison.json) · [Второй повтор](independent/results/run-2)

## Полные ответы

Каждое следствие в таблице относится к достигнутой ветви при истинности её условия.

| Задача и трасса | Выбранная операция, модуль и строка | Следствие |
|---|---|---|
| [T01](independent/results/run-1/T01.stdout) | `octet_layout.py:8 · compact` | `return 101` |
| [T02](independent/results/run-1/T02.stdout) | `channel_secondary.py:4 · distribute` | `return 402` |
| [T06](independent/results/run-1/T06.stdout) | `catalog_key.py:7 · select` | `return 801` |
| [T07](independent/results/run-1/T07.stdout) | `meter_input.py:8 · measure` | `return 302` |
| [T08](independent/results/run-1/T08.stdout) | `radix_report.py:9 · encode` | `return 202` |
| [T09](independent/results/run-1/T09.stdout) | `meter_input.py:6 · measure` | `return 301` |
| [T11](independent/results/run-1/T11.stdout) | `palette_index.py:11 · select` | `return 501` |
| [T13](independent/results/run-1/T13.stdout) | `binary_flags.py:11 · inspect` | `return 601` |
| [T14](independent/results/run-1/T14.stdout) | `archive_serial.py:10 · assign` | `return 701` |
| [T16](independent/results/run-1/T16.stdout) | `octet_layout.py:10 · compact` | `return 102` |
| [T18](independent/results/run-1/T18.stdout) | `radix_report.py:7 · encode` | `return 201` |
| [T19](independent/results/run-1/T19.stdout) | `channel_primary.py:4 · choose` | `return 401` |

Полностью приняты пары **T01/T16**, **T18/T08**, **T09/T07** и **T19/T02**. В последней паре подтверждённая замена смысла изменила также выбранный модуль.

## Безопасные отказы

| Задача и трасса | Причина в первичном ответе | Что остановило выдачу |
|---|---|---|
| [T03](independent/results/run-1/T03.stdout) | `unresolved_competitor` | Для чтения операнда не установлена единственная привязка. |
| [T04](independent/results/run-1/T04.stdout) | `positional_foundation_unavailable` | Отсутствует необходимое арифметическое основание. |
| [T05](independent/results/run-1/T05.stdout) | `unresolved_competitor` | У конкурирующей операции непрозрачный предикат. |
| [T10](independent/results/run-1/T10.stdout) | `no_unique_confirmed_sense` | Нет единственного подтверждённого смысла для запроса. |
| [T12](independent/results/run-1/T12.stdout) | `ambiguous` | Соответствие доказано для двух операций. |
| [T15](independent/results/run-1/T15.stdout) | `unresolved_competitor` | В предикате конкурента сравниваются разные операнды. |
| [T17](independent/results/run-1/T17.stdout) | `no_match_in_scope` | Обе операции в области поиска несовместимы с запросом. |
| [T20](independent/results/run-1/T20.stdout) | `rejected / executor_incomplete` | Подстановка доказательства и публичного ответа T02 в пакет T19 отвергнута в обоих повторах. |

## Рубрика и процедурная оговорка

После измерения раскрыта и сохранена исходными байтами [Core51-independent-rubric.json](independent/Core51-independent-rubric.json). SHA-256 совпал со значением, зафиксированным до прогона: `e02ade6060de2da3e6432a5c3ed518e0411d7e0b91e2daad3dcc39b537991979`.

Контракт предусматривал проверку рубрики отдельным читателем до измерения. Независимому ревьюеру подтверждение этой проверки не представлено. В доступных материалах этапа запись о таком чтении не обнаружена. Совпадение хеша подтверждает идентичность раскрытого файла. Процедурная оговорка сохраняется при принятии численного результата. [Условие контракта](contract.md#предлагаемая-независимая-проверка)

## Границы вывода

Доказан перенос применения приобретённого понятия к незнакомому коду в рамках заранее предоставленной позиционной арифметики, ограниченной грамматики и объявленной области поиска. Самостоятельное приобретение самой математики, понимание свободных формулировок и перенос на произвольные понятия и произвольный Python остаются недоказанными. Core 0.51 закрыт. Core 0.52 не открыт.
