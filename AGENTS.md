Всегда перед ответом обращайся ко мне по имени: Сергей.

# SkynetVS · корневые инструкции (`codex/architecture-v2`)

Работайте строго в `codex/architecture-v2`; сохраняйте ветки, историю и теги. Работающий Desktop, данные владельца, production и сервер обновлений вне переработки. Лабораторные утилиты запускайте отдельно от штатных входов. Файлы Inbox читайте в `D:\SkynetVS-Lab\Inbox`. Полномочия даёт текущее поручение; старые разрешения действуют лишь для своих этапов.

## Экономия контекста: Direct Path, Fast Path и Full Release Path

1. **Direct Path (`Staged Loading 2.0`):** на старте читайте [README.md](docs/project/README.md) (`<= 16 КБ`), сверяйте ветку, `HEAD`, `git status` и поручение. Не сканируйте весь репозиторий и не читайте `verification/audit.py` целиком — перед началом правок запускайте роутер контекста (`< 100–150 мс`) и первой строкой рабочего плана подтверждайте: *«Использую поэтапную загрузку контекста (`ops/context.py`: домен `<...>`, режим `Fast Path` / `Full Release Path`)»*:
~~~powershell
.\.venv\Scripts\python.exe -I -S -B ops/context.py <domain>
.\.venv\Scripts\python.exe -I -S -B ops/context.py --files <path1> [path2 ...]
.\.venv\Scripts\python.exe -I -S -B ops/context.py --changed --strict-frozen
~~~
   Опирайтесь на динамические диапазоны `[L<start>-L<end>]` из `ops/context.py` (`--heading <поиск>`), [Карту Проекта](docs/project/project-map.md), [Карту документации](docs/project/documentation.md) и `ops/nav.py <символ>` при поиске символа.
2. **Fast Path (разработка):** правка в домене → быстрые проверки из `ops/context.py` → `git diff` без сборки EXE.
3. **Full Release Path (сдача / релиз):** пины `audit.py` → `sha256.json` → `sv.py evidence` → `sv.py test` → `sv.py build`/`verify`/`contents`/`probe`/`cycle` → авторизованный **LIVE Win11**.

## Gate Routing Matrix

Читайте профильные правила из `docs/project/rules/` и запускайте гейт **только при совпадении триггера**; несовпадающие строки пропускайте молча.

| Триггер (затронутая область) | Читать правила | Домен `ops/context.py` | Обязательный гейт |
|---|---|---|---|
| `src/skynet/nlu/*`, `intents/targets/entities/classifier` | [voice-dialogue-media.md](docs/project/rules/voice-dialogue-media.md) | `nlu` | `desktop0916_checks.py`, `sv.py test` (`0` байт в `language.py`/`search.py`) |
| `sound.py`, `voice.py`, `mp3_acm.py`, Vosk/TTS | [voice-dialogue-media.md](docs/project/rules/voice-dialogue-media.md) | `voice-tts` | `desktop0914/0915_checks.py`, `turns.py`, `sv.py interruptions` + **LIVE Win11** |
| `src/skynet/ui/*`, `desk.py`, `chat.py` | [voice-dialogue-media.md](docs/project/rules/voice-dialogue-media.md) | `ui-stage` | `modern_release_checks.py`, `desktop0911/0914_checks.py` + **LIVE Win11** |
| `host.py`, `native.py`, `applications/recycle/snapshots` | [desktop-windows.md](docs/project/rules/desktop-windows.md) | `windows-apps` | `desktop0912_checks.py`, `close-guard`, `recycle`, `snapshots` + **LIVE Win11** |
| `ducking.py`, `music.py`, `output.py`, `recording.py` | [desktop-windows.md](docs/project/rules/desktop-windows.md) | `media-ducking` | `desktop0915/0911/099_checks.py`, `sv.py playback` + **LIVE Win11** |
| `civil/temporal/reminder_edit/workspace/inbox` | [models-recovery-disputes.md](docs/project/rules/models-recovery-disputes.md) | `reminders-timers` | `desktop32_checks.py`, `desktop0916_checks.py`, `sv.py disputes` |
| `knowledge/memory/teaching/examples/transfer`, модели | [voice-dialogue-media.md](docs/project/rules/voice-dialogue-media.md) | `memory-learning` | `desktop099_checks.py`, `sv.py migration`, `sv.py models` |
| `lab_*.py`, `profile.py`, `ops/*`, `docs/project/*`, релиз | [stands-and-cleanup.md](docs/project/rules/stands-and-cleanup.md) | `release-lab` | `sv.py evidence`, `r36_unit_checks.py`, `desktop096_checks.py`, `sv.py slots` |

## Координация и оркестрация агентов

- **Совместная работа (Астра/Codex ↔ Antigravity):** при указании владельца используйте `D:\SkynetVS-Lab\Sync`. До правок в `C:\Project\SkynetVS` читайте `lock.md` и `handoff.md` (если занято — не меняйте дерево, сообщите владельцу). Отметьтесь в `lock.md` (агент, задача, область, базовый `HEAD`, время), по завершении поставьте `status: free` и компактно запишите итог в `handoff.md`. Черновики и прототипы храните в `D:\SkynetVS-Lab\Sync\prototypes\`; мусор удаляйте сразу после передачи, секреты и сборки в `Sync` не класть.
- **Codex (Астра):** при запуске/продолжении подтверждённой цели Codex (`Goal`/`Persistent`) применяйте `$skynetvs-swarm` после чтения [.agents/skills/skynetvs-swarm/SKILL.md](.agents/skills/skynetvs-swarm/SKILL.md); предел только для Codex — до 10 разных субагентов за цель (включая завершённых и замены; субагенты Swarm не делегируют дальше). Уважайте отказ владельца от Swarm.
- **Antigravity:** `skynetvs-swarm` исключён через [.agents/skills.json](.agents/skills.json); не подключайте его ни при `/goal`, ни по умолчанию — используйте нативные механизмы Antigravity.
- **Папка Архитектора (`docs/architect/`):** оперативная память Архитектора ([README.md](docs/architect/README.md)) с реестром уже закрытых релизов/багов, текущим этапом и живой очередью планов и замечаний Сергея. Архитектор сверяется с ней в первую очередь (особенно после сжатия контекста чата, чтобы не листать всю документацию и не чинить закрытые задачи повторно) и обновляет её между прогонами; чаты-разработчики (билдеры) файлы в `docs/architect/` не меняют без прямого поручения.
- Всегда сверяйте полный текст `AGENTS.md` с диска до финального маркера конца файла.

## Учёт задач и стратегия

- Ведите единый [реестр задач](docs/project/backlog.md) (ID, ранг, компоненты, факты, статус, исправление, критерий, зависимости); [паритет](docs/desktop/parity.md) уточняйте отдельно. Нарушение безопасности, потерю данных, неверный эффект или P0 исправляйте до допуска. Реестр не расширяет полномочия.
- `sv.py evidence` проверяет реестр, пересчитывает [lab-recheck.json](docs/desktop/evidence/lab-recheck.json) и ведомость (`README.md` и `backlog.md` включены в `sha256.json`). До обновления ведомости сверьте прежний хеш, `git diff` и новые наблюдения; не переносите старые измерения на новый код.
- **Стратегия:** локальный интеллектуальный помощник Windows с максимальной независимостью от сторонних нейросетей (собственные язык, память, рассуждение, приобретение знаний и речевой стек). Сторонние модели — временные и заменяемые; проверяйте ядро при их отключении. Накопительное обучение требует согласия владельца, проверяемого происхождения, отзыва и измерения переноса.

## Безопасность, Desktop B, модели и живые проверки Windows 11

- Единая точка управления — `sv.py --help` ([стенд](docs/desktop/run.md), [паритет](docs/desktop/parity.md)). Ввод проходит через `Host`, голос даёт только предложение; подтверждайте результат перед репликой об успехе; отказы терминальны; `UNKNOWN` запрещает повтор; не засчитывайте `SUBMITTED`, `UNKNOWN`, симуляцию и класс NLU как успех; не подключайте непринятый A3.
- **Не подменяйте реальную Windows 11 заглушками:** мок-тесты (`mock`/`patch.object`) — лишь базовая регрессия и не доказывают Win32/COM ABI, `ActionAuthority`, живой Qt UI, TTS, окна и приложения.
- **Живые тесты — строго по предварительному разрешению Сергея:** если задача затрагивает реальное поведение Windows, UI, озвучку/голос, окна, мультимедиа или системные вызовы, перед сдачей **остановитесь и заранее запросите в чате разрешение у Сергея** (укажите длительность, окна/звук/действия). После разрешения выполните прогон в изолированном профиле на `D:\SkynetVS-Lab` (включая реальное окно, озвучку и эффект), закройте только однозначно созданные тестом окна (без работы пользователя) и запишите доказательства.
- **Защита личных данных и запрет старых live-скриптов:** без нового явного разрешения не запускайте `mic_release_live.py`, `address_live.py`, `silent_live.py`, `volume_live.py`, `routes_live`, `focus_live.py`, `dictation_live.py`, `editor_external.py`, `foreground_live.py`, `loopback-45`; не трогайте рабочий профиль владельца, не блокируйте его сеанс Windows и не удаляйте реальные файлы из его корзины (без отдельного указания проверяйте только чтение состава / `ASK` с немедленной отменой; архивные записи пересчитывайте через `sv.py evidence`). Для разбора сбоев по запросу владельца разрешено строго read-only чтение диагностических журналов в runtime-foundation-* (voice_nlu_trace*.log и операционных логов в logs/) без чтения и изменения самой папки профиля foundation-*, БД напоминаний и настроек владельца.
- **Модели и изоляция:** `C:\Project\SkynetVS\models` ведётся по [models.md](docs/desktop/models.md) (новые веса отдельной версией, не перезаписывать старые, не загружать архивные `joblib`); `models`, `data`, `.env`, журналы и закрытые диагностики вне Git. `verification/simulator.py` и тестовые утилиты не импортируются из продукта (`sv.py contents`).

## Стенды, очистка, Checkpoint и публикация

- Новые стенды, сборки, `TEMP`/`TMP`/`TMPDIR`, кеши, `LOCALAPPDATA` и тестовые профили размещайте внутри `D:\SkynetVS-Lab` (переход на `C:` только по согласованию; место на `D:` проверяйте до крупного прогона). Сверяйте `sv.py slots` до и после; сохраняйте ZIP, подписи, историю, активный/предыдущий слоты, ключи, доказательства, данные владельца и незавершённые опыты. Перед удалением файлов проверяйте импорты, сборку, тесты, ссылки и теги возврата ([stands-and-cleanup.md](docs/project/rules/stands-and-cleanup.md)).
- **Checkpoint и Git:** в одном checkpoint обновляйте затронутые источники истины, `README.md`, `backlog.md`, доказательства и ведомость. Публикуйте обычным fast-forward только в разрешённую ветку (force-push запрещён; при конфликте или смене вершины остановитесь), затем сверьте удалённый SHA. Для `main` нужны независимая приёмка точного коммита и отдельное явное разрешение владельца.
- **Публикация обновлений (только в порученном этапе выпуска):** после checkpoint и независимой приёмки пакета спросите владельца «Опубликовать версию X в канале Lab на сервере обновлений?» с версией и полным SHA-256. После явного подтверждения сверьте SHA-256 принятого пакета (пересборка с новым SHA-256 требует новой приёмки и подтверждения), подпишите манифест штатным ключом, сохраните предыдущий пакет с манифестом, опубликуйте, проверьте подпись, скачайте по HTTP и сверьте размер и SHA-256. Для `Preview` нужно отдельное явное разрешение владельца.

<!-- End of SkynetVS root instructions -->
