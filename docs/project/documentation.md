# Карта ответственности

| Вопрос | Источник истины | Реализация и проверка |
|---|---|---|
| Статус, ограничения и полномочия | [Передача](README.md), [правила](../../AGENTS.md) | HEAD, git status, поручение владельца |
| Критерии и последовательность | [План](transition.md) | [Контракты](../../verification/contracts.py) |
| Архитектура, решения, ограничения и очистка | [Аудит B](../desktop/README.md) | [Host](../../src/skynet/host.py), [порт Windows](../../src/skynet/native.py) |
| Сопоставление с 0.8.9 | [Паритет](../desktop/parity.md) | [Корпус](../../verification/intents.json), [живые наблюдения](../desktop/evidence/live) |
| Владельцы действий и изоляция тестов | [Отчёт B](../desktop/README.md), [модули EXE](../desktop/evidence/contents.json) | [Координатор](../../src/skynet/host.py), [хранилище](../../src/skynet/effects.py), [модель стенда A](../../verification/simulator.py), [повтор](../../verification/runtime.py) |
| Выходы и громкость Windows | [Настройки](../desktop/run.md), [отмены в EXE](../desktop/evidence/exe.json), [испытания с подменой](../desktop/evidence/experience.json) | [Назначения](../../src/skynet/output.py), [порт](../../src/skynet/native.py), [проверки](../../verification/output_trials.py) |
| Запуск и закрытие приложений | [Инструкция](../desktop/run.md), [первичные данные](../desktop/evidence/apps.json) | [Идентичность программы](../../src/skynet/applications.py), [порт Windows](../../src/skynet/native.py), [испытание](../../verification/application_trials.py), [окно](../../verification/window_fixture.cpp) |
| Выбор цели и ответы | [Интерфейс](../desktop/run.md), [оценка NLU](../desktop/models.md) | [Каталог](../../src/skynet/targets.py), [тип вопроса](../../src/skynet/dialogue.py), [проверка](../../verification/target_trials.py) |
| Веб-команды и уточнения | [Порядок действий](../desktop/run.md) | [Поиск](../../src/skynet/search.py), [продолжение вопроса](../../src/skynet/host.py), [проверка назначения](../../verification/experience.py) |
| Настройки и распознавание | [Реестр моделей](../desktop/models.md), [запуск](../desktop/run.md) | [Импорт](../../src/skynet/vosk_pack.py), [панель](../../src/skynet/pack_ui.py), [второй декодер](../../src/skynet/decoder.py), [проверка Qt](../../verification/speech.py) |
| Напоминания, голосовой цикл и запись | [Инварианты и результаты](../desktop/README.md) | [Время](../../src/skynet/temporal.py), [окно ввода](../../src/skynet/voice.py), [проверки](../../verification/experience.py), [непрерывное ожидание](../../verification/cadence.py), [конец фразы](../../verification/turns.py), [задержка](../../verification/latency.py), [голосовые ответы](../../src/skynet/responses.py), [проверка PCM](../../src/skynet/sound.py) |
| Диктовка и захват | [Границы Windows](../desktop/parity.md) | [Поля](../../src/skynet/win32.py), [согласие](../../src/skynet/native.py), [скрытые поля](../../verification/editor_live.py), [декодер](../../verification/audiocheck.cpp) |
| Подтверждение записи | [Контракт](../desktop/README.md), [стенд](../desktop/run.md) | [Запрос и состав](../../src/skynet/recording.py), [декодер](../../src/skynet/media_check.cpp), [сборка](../../ops/media.py), [образцы](../../verification/media_fixture.cpp), [экспорт и сбой](../../verification/recording_trials.py) |
| Личные фразы и отзыв | [Правила и ограничения](../desktop/README.md) | [Типы уроков](../../src/skynet/knowledge.py), [проверка оснований](../../src/skynet/memory.py), [учебный канал](../../src/skynet/voice.py), [испытание](../../verification/experience.py) |
| Модели и обучение | [Реестр](../desktop/models.md) | [Хранилище](../../ops/vault.py), [контракт](../../src/skynet/resources.json), [оценка](../../verification/evaluate.py) |
| Запуск и проверка | [Стенд](../desktop/run.md) | [Команды](../../sv.py), [сборка](../../ops/package.py), [слоты](../../ops/slots.py), [откат](../../verification/recovery.py), [пересчёт](../../verification/audit.py) |
| История A и возврат | [Возврат](../foundation/recovery.md), [полная база](https://github.com/Daystat-debug/SkynetVS/tree/afe967367b6e799a4896987cc9f89e4f0628f2e8) | [Git-проверка](../../ops/history.py) |

В том же checkpoint меняйте затронутые контракты, проверку, отчёт, состояние и следующий результат. Первичные измерения прошлых версий остаются в своём коммите. Для новой поставки обновите привязку проверяющего к фактическому составу. Файл verification/audit.py --seal создаёт новую ведомость только при отсутствии существующей. Доверие к ней начинается с независимо сверенного Git-коммита.
