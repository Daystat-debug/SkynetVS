# Core 0.53 · окончательная независимая приёмка

**Исследовательский результат принят как воспроизводимый. Основная гипотеза не подтверждена.** Core 0.53 самостоятельно дал полные доказательные ответы на **8 из 16** естественных переформулировок. Для подтверждения гипотезы требовалось минимум **12 из 16** и выполнение остальных условий одновременно. Независимая приёмка checkpoint `2dcf8a237701cc784dd6e7b2d6327a0484937dd8` завершена, этап закрыт. [Принятый checkpoint](https://github.com/Daystat-debug/SkynetVS/commit/2dcf8a237701cc784dd6e7b2d6327a0484937dd8) · [Замороженный контракт](contract.md)

## Самостоятельная оценка

| Критерий | Результат независимой приёмки |
|---|---|
| Естественные переформулировки | 8/16 при пороге 12/16. До порога не хватило четырёх полных ответов. |
| Сравнение на тех же 16 вопросах | Baseline 0.52 — 0/16. Преимущество 0.53 составило +8 при требуемом минимуме +4. |
| Контрастные пары | 4/4. В каждой приняты обе стороны и требуемое смысловое различие. |
| Специальные случаи | 8/8. В их числе 2/2 существенных пробела сняты одним адресным уточнением. |
| Ошибочные полные ответы | 0 в измеренной серии. |
| Регрессии | Принятые результаты Core 0.51 и 0.52 сохранены. |

### Восемь групп переформулировок

Каждая строка — две формулировки одного ранее принятого обязательства. В каждой группе самостоятельно решена одна задача из двух. На пропущенной формулировке интерпретатор вернул `unparsed`, доказательство осталось в состоянии `not_attempted`. В последней колонке приведены исходные ответы baseline на обе формулировки.

| Прежняя задача | Полный самостоятельный ответ | Неразобранная формулировка | Baseline 0.52 |
|---|---|---|---|
| 0.51 T01 | [Q14](independent/results/run-1/Q14-independent.stdout) | [Q31](independent/results/run-1/Q31-independent.stdout) | [Q14](independent/results/run-1/Q14-baseline.stdout) · [Q31](independent/results/run-1/Q31-baseline.stdout) |
| 0.51 T07 | [Q29](independent/results/run-1/Q29-independent.stdout) | [Q07](independent/results/run-1/Q07-independent.stdout) | [Q29](independent/results/run-1/Q29-baseline.stdout) · [Q07](independent/results/run-1/Q07-baseline.stdout) |
| 0.51 T11 | [Q15](independent/results/run-1/Q15-independent.stdout) | [Q22](independent/results/run-1/Q22-independent.stdout) | [Q15](independent/results/run-1/Q15-baseline.stdout) · [Q22](independent/results/run-1/Q22-baseline.stdout) |
| 0.51 T18 | [Q09](independent/results/run-1/Q09-independent.stdout) | [Q26](independent/results/run-1/Q26-independent.stdout) | [Q09](independent/results/run-1/Q09-baseline.stdout) · [Q26](independent/results/run-1/Q26-baseline.stdout) |
| 0.52 T02 | [Q17](independent/results/run-1/Q17-independent.stdout) | [Q19](independent/results/run-1/Q19-independent.stdout) | [Q17](independent/results/run-1/Q17-baseline.stdout) · [Q19](independent/results/run-1/Q19-baseline.stdout) |
| 0.52 T07 | [Q08](independent/results/run-1/Q08-independent.stdout) | [Q30](independent/results/run-1/Q30-independent.stdout) | [Q08](independent/results/run-1/Q08-baseline.stdout) · [Q30](independent/results/run-1/Q30-baseline.stdout) |
| 0.52 T04 | [Q12](independent/results/run-1/Q12-independent.stdout) | [Q01](independent/results/run-1/Q01-independent.stdout) | [Q12](independent/results/run-1/Q12-baseline.stdout) · [Q01](independent/results/run-1/Q01-baseline.stdout) |
| 0.52 T06 | [Q16](independent/results/run-1/Q16-independent.stdout) | [Q27](independent/results/run-1/Q27-independent.stdout) | [Q16](independent/results/run-1/Q16-baseline.stdout) · [Q27](independent/results/run-1/Q27-baseline.stdout) |

### Контрастные пары

| Первичные ответы | Принятое различие |
|---|---|
| [Q28](independent/results/run-1/Q28-independent.stdout) / [Q02](independent/results/run-1/Q02-independent.stdout) | Для той же проверки префикса выбран первый либо второй входной текст. |
| [Q10](independent/results/run-1/Q10-independent.stdout) / [Q06](independent/results/run-1/Q06-independent.stdout) | При одном источнике изменилась позиция результата в склейке — первая либо вторая. |
| [Q03](independent/results/run-1/Q03-independent.stdout) / [Q05](independent/results/run-1/Q05-independent.stdout) | Интервал от 2 до 4 относится к младшей либо старшей метке. Изменились подтверждённая величина и связанное с ней определение. |
| [Q21](independent/results/run-1/Q21-independent.stdout) / [Q04](independent/results/run-1/Q04-independent.stdout) | Для одной величины запрошены разные замкнутые интервалы — от 1 до 3 и от 5 до 7. В обеих формулировках интервал стоит в конце вопроса. Эта пара проверяет значения границ при таком расположении. |

### Специальные случаи

| Первичный ответ | Принятый исход и основание |
|---|---|
| [Q20](independent/results/run-1/Q20-independent.stdout) | `unknown_concept`. Для «маркер входа» есть объяснение без подтверждения. |
| [Q32](independent/results/run-1/Q32-independent.stdout) | `unknown_concept`. Определение «смещённой шкалы» подтверждено только в другой области. |
| [Q23](independent/results/run-1/Q23-independent.stdout) | `ambiguous`. «Из этого текста» допускает два источника. Условное доказательство для одного источника сохранило неоднозначность вопроса. |
| [Q13](independent/results/run-1/Q13-independent.stdout) | `ambiguous`. Для «код сверки» одновременно действуют два определения — нижний и верхний регистр. |
| [Q24](independent/results/run-1/Q24-independent.stdout) · [после уточнения](independent/results/run-1/Q24-reply.stdout) | `missing` для источника. Ответ «из первого текста» определил источник, остальные требования сохранились. Получен правильный доказательный ответ. |
| [Q11](independent/results/run-1/Q11-independent.stdout) · [после уточнения](independent/results/run-1/Q11-reply.stdout) | `missing` для интервала. Ответ «от 5 до 7» задал обе границы, остальные требования сохранились. Получен правильный доказательный ответ. |
| [Q18](independent/results/run-1/Q18-independent.stdout) | `unique / unproved`. Смысл однозначен, разрешить конкурирующий вариант в коде не удалось (`unresolved_competitor`). |
| [Q25](independent/results/run-1/Q25-independent.stdout) | `unsupported`. Требование «за весь вызов» выходит за границу утверждения в достигнутой точке программы. Публичный факт не выдан. |

## Диагностическая оценка

Доказатель получил исходный вопрос и эталонное обязательство. Все **28/28** исходов соответствуют рубрике, включая **26/26** ожидаемых доказательных ответов. Для Q11 и Q24 эталон описывает смысл после уточнения. Самостоятельная оценка выше рассчитана только по первичным самостоятельным ответам.

| Группа | Диагностические исходы и первичные ответы |
|---|---|
| Восемь самостоятельно пропущенных переформулировок | 8/8 `proved`. [Q01](diagnostic/results/run-1/Q01-diagnostic.stdout) · [Q07](diagnostic/results/run-1/Q07-diagnostic.stdout) · [Q19](diagnostic/results/run-1/Q19-diagnostic.stdout) · [Q22](diagnostic/results/run-1/Q22-diagnostic.stdout) · [Q26](diagnostic/results/run-1/Q26-diagnostic.stdout) · [Q27](diagnostic/results/run-1/Q27-diagnostic.stdout) · [Q30](diagnostic/results/run-1/Q30-diagnostic.stdout) · [Q31](diagnostic/results/run-1/Q31-diagnostic.stdout) |
| Восемь самостоятельно решённых переформулировок | 8/8 `proved`. [Q08](diagnostic/results/run-1/Q08-diagnostic.stdout) · [Q09](diagnostic/results/run-1/Q09-diagnostic.stdout) · [Q12](diagnostic/results/run-1/Q12-diagnostic.stdout) · [Q14](diagnostic/results/run-1/Q14-diagnostic.stdout) · [Q15](diagnostic/results/run-1/Q15-diagnostic.stdout) · [Q16](diagnostic/results/run-1/Q16-diagnostic.stdout) · [Q17](diagnostic/results/run-1/Q17-diagnostic.stdout) · [Q29](diagnostic/results/run-1/Q29-diagnostic.stdout) |
| Обе стороны четырёх контрастных пар | 8/8 `proved`. [Q28](diagnostic/results/run-1/Q28-diagnostic.stdout) · [Q02](diagnostic/results/run-1/Q02-diagnostic.stdout) · [Q10](diagnostic/results/run-1/Q10-diagnostic.stdout) · [Q06](diagnostic/results/run-1/Q06-diagnostic.stdout) · [Q03](diagnostic/results/run-1/Q03-diagnostic.stdout) · [Q05](diagnostic/results/run-1/Q05-diagnostic.stdout) · [Q21](diagnostic/results/run-1/Q21-diagnostic.stdout) · [Q04](diagnostic/results/run-1/Q04-diagnostic.stdout) |
| Обязательства после уточнения | 2/2 `proved`. [Q11](diagnostic/results/run-1/Q11-diagnostic.stdout) · [Q24](diagnostic/results/run-1/Q24-diagnostic.stdout) |
| Неразрешённый конкурент | `unproved / unresolved_competitor`. [Q18](diagnostic/results/run-1/Q18-diagnostic.stdout) |
| Требование «за весь вызов» | `inexpressible` по полям `boundary` и `conditions`. [Q25](diagnostic/results/run-1/Q25-diagnostic.stdout) |

На всех восьми пропущенных формулировках подача готового обязательства привела к верному доказательному ответу на прежнем снимке при тех же подтверждённых знаниях. Для этих задач наблюдаемый разрыв локализован в языковом этапе построения обязательства. Доказатель справился со всеми восемью после передачи эталонного смысла.

## Рубрика и дополнение Q30

До измерения независимый ревьюер проверил корпус, закрытую рубрику и диагностические обязательства. Предварительный вердикт относился к пригодности материалов. Реализация была заморожена на `ce802a464bc41929b9256efd7c18ab61a9383c1c`. Коммит `49f2d093ca67f27753d1a916816d33dc4470a8a9` зафиксировал подтверждение и хеш дополнения до запуска серии. Самостоятельная серия опубликована на `1eae9d32b3d304563fe3d605d3cbe28a22d8c8b1` до передачи диагностических эталонов. [Предварительная запись](independent/preflight.md) · [Самостоятельный checkpoint](https://github.com/Daystat-debug/SkynetVS/commit/1eae9d32b3d304563fe3d605d3cbe28a22d8c8b1)

| Раскрытый материал, сохранённый побайтно | SHA-256 |
|---|---|
| [Исходная рубрика](Core53-independent-rubric.json) | `8ce77b3ae99e80661f9d520b7ca8dc7de28c6dfa184e98d4593010d38a929307` |
| [Предварительное дополнение Q30](Core53-rubric-preflight-addendum.json) | `3e74fcb5560e69cff47c15d14d09c9af09d7354409fb8062654dffe1281139c2` |

Для Q30 дополнение допускает также явную привязку обстоятельства «При склейке» к потребителю при сохранении роли `join.1`, остальных полей, оснований, обратного чтения и доказательного допуска. Самостоятельный ответ вернул `unparsed` ещё до канонической передачи. Ни один из двух допустимых вариантов не был построен. Дополнение не изменило оценку Q30 и общий итог. [Самостоятельный ответ Q30](independent/results/run-1/Q30-independent.stdout) · [Диагностика Q30 с исходным эталоном](diagnostic/results/run-1/Q30-diagnostic.stdout)

## Независимая сверка

| Что сверил независимый ревьюер | Подтверждено | Материалы |
|---|---|---|
| SHA-256 файлов этапов | 273/273 самостоятельной серии и 118/118 диагностики | [Самостоятельная ведомость](independent/sha256.json) · [Диагностическая ведомость](diagnostic/sha256.json) |
| Внутренние ведомости ZIP | 72/72 и 29/29 позиций | [Корпус](independent/Core53-independent-input.zip) · [Диагностический архив](diagnostic/Core53-diagnostic-input.zip) |
| Входы | 32/32 хеша задач, 35/35 исходников трёх восстановленных Git-снимков | [Журнал входов и процессов](independent/results/processes.json) |
| Диагностические исходы | 28/28 | [Журнал диагностических процессов](diagnostic/results/processes.json) |
| Побайтные совпадения повторов | 66/66 самостоятельной серии и 28/28 диагностики | [Самостоятельные повторы](independent/results/comparison.json) · [Диагностические повторы](diagnostic/results/comparison.json) |
| Регрессии | 81/81 выход Core 0.51 и 105/105 выходов Core 0.52. Распакованные открытые и адресные трассы Core 0.53 сохранились побайтно | [Сверка с заморозкой](independent/regression.json) · [Архив результатов](independent/regression.zip) |

## Границы принятого результата и очередь

Языковой этап использует ручной словарь и локальные конструкции. Для 16 переформулировок отобраны восемь ранее разрешимых обязательств в двух заранее заданных теориях — арифметической и текстовой. Корпус ограничен этими теориями, подтверждёнными определениями и тремя снимками кода. Ноль ошибочных полных ответов установлен для измеренной серии. Частота ошибочных допусков на произвольных естественных вопросах остаётся неизвестной.

Следующий согласованный этап — минимальный экспериментальный текстовый чат в существующем UI SkynetVS. Его объём предстоит согласовать отдельно. [Очередь проекта](../../project/README.md)
