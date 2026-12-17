# Desktop 3.1 · лабораторный интерфейс PySide6 и референс HTML 3.1 (итерация v3)

**Статус:** лабораторный кандидат на повторную независимую приёмку после точечной доработки выбора таймера и очистки стенда (отдельный вход `src/skynet/ui_lab.py`, штатные `src/skynet/desk.py`, `src/skynet/main.py`, `host.py`, `interface.py`, `indication.py`, `sound.py` не изменены).
**Зафиксированная база:** ветка `codex/architecture-v2`, коммит `677bf5191aed643bc1728796a975d55117a70115`, дерево `8b040444a5c95e14d5e229f0d5fe287784bbb56e`.
**Предыдущие локальные коммиты (сохранены):** `c08f51f903a8c9a08f6275c88e6f3ac82e468c29` (v1), `e780c45ca76695d23b637180a10ad69f003bbdba` (v2).

## 1. Архитектура и исправления v2–v3

Пакет `src/skynet/ui/` реализует компактный спутник (режим Б по умолчанию, режим А опционально) и развёрнутое окно с рабочим разделом **«Команды»** и единственной переносимой сферой `Orb`:

- `src/skynet/ui/state.py` — чистая модель состояния (`UIState`, `PendingDecision`, `PendingClarification`, проверка истечения `now >= until`, технические метаданные для раздела «Диагностика»).
- `src/skynet/ui/service.py` — адаптеры поверх реальных `Desktop.voice_state()` (один снимок на тик, доставка ровно одного `Desktop.interrupt_reply()`) и `Console`/`Host`:
  - поддержка вложенного `followup` у `DENIED` (например, `ask_reminder` при неоднозначной отмене напоминаний);
  - выбор единиц таймера (`ask_unit`) берёт число напрямую из связанного вопроса `Host.answer_slot(nonce)` (без второго независимого разбора) и выводит короткие различимые кнопки `«7 минут»`, `«7 секунд»`, `«7 часов»` (либо `«Минуты/Секунды/Часы»` + исходная фраза при недоступности числа), а последствие выбора вынесено в отдельную строку (`сразу запустит таймер` / `подготовит замену с подтверждением` / `прежний таймер уже завершился`);
  - внятное объяснение отказов `ack_timer_first`, `stale`, `changed`, `expired_or_untrusted` без вывода сырых внутренних кодов на основной экран;
  - при вводе другой команды во время активного уточнения и отказе `Host` набранный текст сохраняется как черновик без автоотправки и без воскрешения закрытого вопроса; штатный ответ `«второе»` на выбор напоминания сохранён;
  - в `ui_lab.py` обработчик `atexit` сначала закрывает `Host` (освобождая файловые блокировки SQLite на Windows), затем удаляет **только** свою `run-<token>` даже при необработанном исключении до явного `close()`. Принудительный `os._exit` измерен отдельно (не обходится через `atexit`; для будущей итерации предлагается опциональная очистка устаревших `run-*` по файлу PID-блокировки при ручном запуске `ui_lab.py`).
  - явное отделение лабораторной имитации записи от реального захвата Windows в ответе «Состояние системы»;
  - человекочитаемые подписи действий без технических кодов (`Host/A2`, `CREATE_REMINDER`, `CLOSE_APP`) на основном экране.
- `src/skynet/ui/coordinator.py` — владеет строго одним `Orb`:
  - фактическое `VoiceState` (включая `speaking / unknown / true`) больше **никогда** не подменяется на `confirming` при появлении решения; предупреждение и кнопка `Прервать` остаются доступны в обоих окнах, а прерывание сохраняет цель и срок плана;
  - истечение решения и уточняющего вопроса проверяется по тем же часам и границе `now >= until`, что и в `Host`: снимается блокировка нового ввода, сохраняется черновик без автоотправки, не вызываются устаревшее подтверждение или общая отмена.
- `src/skynet/ui/compact.py` — компактный спутник (`74×74` ↔ `324 px`):
  - проверка **фактического переполнения** `target_view` по полосе прокрутки и метрикам документа (независимо от шрифта и DPI): при обрезке (включая 111-символьное реальное напоминание) `Принять` блокируется и предлагается `Полный вид ↗`;
  - полоса и кнопка остановки имитации записи остаются видимыми и доступными даже при сворачивании в сферу;
  - клавиатурная отмена (`Esc` и кнопка `Отменить`).
- `src/skynet/ui/window.py` — развёрнутое окно с одной левой навигацией, рабочим разделом «Команды», чистыми подписями, сохранением позиции прокрутки `target_view` при обновлениях голоса и тиках записи, отдельной страницей «Диагностика» для технических кодов и клавиатурной отменой (`Esc`).
- `src/skynet/ui/orb/` — нативная сфера «Ядро и созвездие» (PySide6 + WGL + GLSL), унаследованная из `Sync/prototypes/skynetvs-native-orb`.
- `src/skynet/ui_lab.py` — отдельный лабораторный вход (`python -m skynet.ui_lab --surface expanded --workarea 1280x720`):
  - `_SafeBoundaryPlatform.health()` подменяет чтения `output.snapshot()` и `win32.volume()` (`0` обращений к устройствам в лабораторном режиме);
  - сохраняет ограничение `Pack` (`vosk_pack.LAB`), размещает ресурсы и одноразовый профиль в уникальной папке `run-<token>` внутри стенда даже при внешнем `TEMP`, удаляет **только** созданную этим запуском папку при нормальном и аварийном завершении (соседние контрольные файлы и чужие профили не затрагиваются).

## 2. Происхождение файлов (`унаследовано / изменил / написал сам`)

| Путь | Происхождение | Примечание |
|---|---|---|
| `src/skynet/ui/orb/motion.py`, `volume.py` | **унаследовано** (Astra `skynetvs-native-orb`) | Без содержательных правок (переводы строк в LF по `.gitattributes`) |
| `src/skynet/ui/orb/large.frag`, `compact.frag` | **унаследовано** (Astra `skynetvs-native-orb`) | Побайтные копии (`6fa74114…`, `b2fb664f…`) |
| `src/skynet/ui/orb/orb.py`, `layers.py` | **изменил** (на базе Astra `skynetvs-native-orb`) | Пакетные импорты, размеры `42/44/78/96 px`, безопасный `.get(...)` в `warning()`, бейдж `br=5.5` |
| `src/skynet/ui/orb/__init__.py` | **написал сам** | Экспорт пакета `Orb`, `SIZES`, `Volume` |
| `src/skynet/ui/{__init__,state,service,theme,compact,window,coordinator}.py` | **написал сам** | Архитектура Desktop 3.1 на PySide6 (v1 + исправления v2) |
| `src/skynet/ui_lab.py` | **написал сам** | Отдельный лабораторный вход, CLI `--workarea`/`--stand`/`--smoke-exit`, очистка своего прогона |
| `verification/desktop31_review.py`, `desktop31_v2_checks.py`, `desktop31_v3_timer_checks.py` | **написал сам** | Проверки Qt (QTest), Orb (GPU/CPU, 100%/125%), Host/Console, `Desktop.voice_state()`, до/после v2 и v3 (все 3 кнопки таймера, ширина/отступы, клавиатура/мышь, `ack_timer_first`, черновик при уточнении, исключение без `close()`) |
| `verification/audit.py`, `docs/desktop/evidence/sha256.json` | **изменил** | Закреплены SHA-256 файлов Desktop 3.1 для `sv.py evidence` без изменения прежних пинов `build49/R38/R23/R39/R40` |
| `docs/desktop/desktop31.md` | **написал сам** | Документация этапа 3.1 |
| `skynetvs-stage3.1-v2-desktop.html` (вне Git, в архиве ревью v2) | **изменил** (на базе v1 HTML) | Сохранение черновика при выборе примера/отмене из списка и защита активного уточнения; прежние 6 исправлений и регрессии сохранены |

## 3. Команды запуска и повтора из чистого дерева

Из корня клона/архива (CPython 3.12 + PySide6 6.8.3 + NumPy, без сети):

```powershell
$py = 'D:\SkynetVS-Lab\desktop-089\env\Scripts\python.exe'
$env:PYTHONPATH = "$PWD\src"

# 1. Ручной лабораторный запуск (работает и при внешнем системном TEMP)
$env:QT_QPA_PLATFORM = 'windows'
& $py -m skynet.ui_lab --surface expanded --workarea 1280x720

# 2. Автоматическая проверка CLI (быстрый чистый выход и проверка очистки)
& $py -m skynet.ui_lab --surface expanded --workarea 1280x720 --backend cpu --smoke-exit

# 3. Полный набор Desktop 3.1 на видимом Windows QPA (реальный системный масштаб 125%, DPR=1.25)
$env:QT_QPA_PLATFORM = 'windows'
& $py verification\desktop31_review.py --mode all --out .\out --dpi-label real_125pct --scale-mode real --screenshots --shot-prefix qt_windows --orb-sheet

# 4. Offscreen 100% и 125%
$env:QT_QPA_PLATFORM = 'offscreen'; $env:QT_SCALE_FACTOR = '1'
& $py verification\desktop31_review.py --mode all --out .\out --dpi-label 100% --scale-mode simulated_qt_scale_factor --screenshots --shot-prefix qt_offscreen
$env:QT_SCALE_FACTOR = '1.25'
& $py verification\desktop31_review.py --mode orb --out .\out --dpi-label 125% --scale-mode simulated_qt_scale_factor --shot-prefix qt_offscreen

# 5. Адресные проверки v2 (падают 0/6 на родителе c08f51f9, проходят 6/6 на потомке)
$env:QT_QPA_PLATFORM = 'offscreen'; $env:QT_SCALE_FACTOR = '1'
& $py verification\desktop31_v2_checks.py $PWD D:\SkynetVS-Lab\AG-Desktop31-20261216 --out .\out\v2_checks.json --expect-pass

# 6. Штатные проверки ведомости и контрактов
& $py sv.py --python $py evidence
& $py sv.py --stand .\tmp-stand --python $py test
```

## 4. Измерения и различия платформ/шрифтов

- **До/после v2 (одинаковые пользовательские действия):**
  - Qt `desktop31_v2_checks.py`: на родителе `c08f51f9` **0/6 PASS** (все 6 дефектов воспроизведены), на потомке **6/6 PASS** на `offscreen 100%`, `offscreen 125%` и видимом `windows real 125%`.
  - HTML `check_html.py` (Chrome 158.0.8127.108): v1 терял черновик на примере и отмене напоминания и подменял активный вопрос; v2 сохраняет черновик (`example/reminder/close = true`) и защищает вопрос (`before=true, after=true, decision=false, blocked=true`). Полный набор Firefox 162.0: **8/8 PASS**.
- **Задержка ввода при включённой анимации `Orb` (`animated=True`, `NVIDIA RTX 5070 Ti`, Windows QPA 125%):**
  - Одиночная клавиша (`QKeyEvent KeyPress+KeyRelease + processEvents()`, шаг 8 мс, `N=30`): медиана `1.867 мс`, p95 `2.541 мс`.
  - Ввод целой команды (`привет` + `Enter` + реальный `Host` + отрисовка Qt, шаг 12 мс, `N=10`): медиана `27.248 мс`, p95 `38.815 мс`.
- **Строгий фокус:** при автооткрытии компактной карточки ошибки `app.focusWidget()` остаётся на фоновом `QPlainTextEdit`, а следующий введённый символ `Z` попадает в редактор (`«Текст пользователяZ»`), не в SkynetVS.
- **Различия Windows vs Linux (шрифт и метрики):** на Windows (Segoe UI / Sans Serif 9pt) строки переносятся шире, чем в Linux OpenAI Sans: для `real_target` (111 симв.) максимум прокрутки `target_view` составляет `8` на Windows против `2` на Linux, для `long` (599 симв.) — `10` на Windows против `8` на Linux. Благодаря проверке фактического переполнения оба случая корректно блокируют `Принять` в компактной карточке.

## 5. Парная диагностика `sv.py shell` и честные ограничения

1. **Парный запуск `voice_display.exercise` (старый `desk.py` из базы `677bf519` vs кандидат)** при одинаковом шрифте (`Sans Serif 9.0pt`), Qt 6.8.3, размерах `900×620` и `1060×730` и масштабах `1` и `1.25` показал **идентичный сбой** на базе и на кандидате: `ValueError: button outside viewport` для кнопки «Перечислить входы» на странице 3 (`wh=[874, 31]`, `contentsRect=[0, 0, 874, 31]`, при ширине области прокрутки `viewport_wh=[579, 453]` на `900×620` и `[713, 563]` на `1060×730`, `visibleRegion=[147, 0, 579, 31]` / `[80, 0, 713, 31]`). Сбой относится к неизменённому `desk.py` и в рамках данной задачи не исправляется.
2. **Масштаб `100%`** проверялся через `QT_SCALE_FACTOR=1` в `offscreen`, так как на текущем хосте Windows задан реальный системный масштаб `125%` (`DPR=1.25`).
3. **Разделы этапа 3.2** («Спросить Core», «Обучение», «Напоминания», «Окна и запись») отмечены как `этап 3.2`; реальные микрофон, озвучивание, системные действия Windows, сборка EXE и выпуск не выполнялись.

---

## 6. Desktop RC 3.2 · продуктовая интеграция, I06 и Windows-сборка (`build50-rc32-final`)

**Статус:** самопроверка Antigravity завершена, локальный Windows-кандидат передан владельцу для личной проверки. Независимая приёмка, `main` и сервер обновлений не объявлялись и не затрагивались.

### Что реализовано сверх 3.1

- **Штатный I06 (`src/skynet/reminder_edit.py` + `host.py` + `interface.py`):** календарная правка ожидающего `CREATE_REMINDER` до локального согласия через `capture_edit` / `apply_edit` под блокировкой `Host` с сохранением 15-секундного срока, автоснятием собственного просроченного предложения без клика (`expire_own_reminder`), защитой от случайного подтверждения прежнего времени при непустом черновике и отменой без запуска новой задачи при переключении темы.
- **Все 7 разделов Desktop 3.2 (`src/skynet/ui/pages.py`, `src/skynet/ui/desktop_shell.py`):**
  1. *Команды и история* — реальный `Host`/`Console`, I06-поправки, уточнения, `WAITING`/`SUBMITTED`/`UNKNOWN`, перенос единой сферы между компактным и развёрнутым окнами.
  2. *Напоминания и таймер* — реальный счётчик таймера, список `host.world.notices()`, явное прочтение (`Прочитано` / `Все прочитаны`), отмена через `draft_removal` + подтверждение Host.
  3. *Спросить Core* — реальный `chat.sqlite3`, архив `0.8.9`, отдельный worker Core 0.53, сохранение черновиков по диалогам, 4 вкладки подробностей; ответы чата не исполняются как команды.
  4. *Обучение и память* — контексты `Дома`/`На работе`, короткие имена, личные фразы, очередь примеров, отзыв (`erase`), локальные копии; веса NLU не меняются.
  5. *Окна и запись* — реальный выбор окна/поля, привязка программы, сеансовые разрешения снимков и записи с жёсткой изоляцией F06/R39.
  6. *Настройки* — сохранение в `settings.json` с атомарной заменой и очисткой `.tmp` (R39), сбросом сеансовых флагов на диске, индикацией неприменённых правок, выбором `ui_mode` (`modern`/`classic`) и `compact_mode` (`B`/`A`), без перезаписи статуса микрофона в шапке (R40).
  7. *Голос и диагностика* — единый `VoiceState`, версии компонентов, живой `Host.health()`, сверка спорных операций без утечки текстов и IP.
- **Единый жизненный цикл и безопасный возврат (`desk.py`, `main.py`, `sv.py`, `ops/package.py`):**
  - Один `Host`, один профиль, один `Orb` (останавливает отрисовку в скрытом состоянии), переключение «Новый интерфейс (3.2)» ⇄ «Прежний интерфейс» и пункт в трее, автоматический возврат к прежнему окну при сбое инициализации.
  - Исправлен сбой `sv.py shell` («Перечислить входы» за пределами viewport в `desk.py`), обновлён `revision_trials.py` под R41 (`forged`), исправлен `desktop31_v2_checks.py` при `TEMP` внутри стенда, добавлен чистый выход второго экземпляра (`rc=2`) без окна исключения PyInstaller.
  - Эталон HTML v2 сохранён в Git: `docs/project/prototypes/skynetvs-stage3.1-v2-desktop.html` (SHA-256 `ffb0c55f70c1e267671f363581897b2e5304357d92183d5e5812eb4e9ef923c6`).
  - В упаковку `ops/package.py` включены GLSL-шейдеры (`compact.frag`, `large.frag`) и `PySide6/opengl32sw.dll` (CPU-резерв); `skynet.ui_lab` явно исключён из продуктового EXE (`sv.py contents`).

### Локальная Windows-сборка `build50-rc32-final` и команды повтора

- **Архив:** `SkynetVS.zip`, 190 415 989 байт, SHA-256 `f5aaa98195a9e0ed177dead42aa6ebcd91ab2f8112368df1597e0efba0c329c0` (713 файлов)
- **EXE:** `SkynetVS.exe`, SHA-256 `9331826f2489131dcaf53ac480dcda62ff7193fb86705f54654948ee16eb2f9f`
- **Отпечаток тестового ключа (`--pin`):** `516d100edff4921ae7aa67abfa1b3f32459dbbfb86a1f26e4fcfaeb9979f0472`

```powershell
$py = 'D:\SkynetVS-Lab\desktop-089\env\Scripts\python.exe'
$stand = 'D:\SkynetVS-Lab\DesktopRC-20261217'
$pin = '516d100edff4921ae7aa67abfa1b3f32459dbbfb86a1f26e4fcfaeb9979f0472'

# Запуск проверенного RC 3.2 с отдельным тестовым профилем:
& $py -I -B -X utf8 sv.py --stand $stand --python $py launch build50-rc32-final --pin $pin --profile desk-sergey-rc32 --ui modern

# Повтор всех продуктовых проверок Desktop 3.2 (Windows QPA + скриншоты):
$env:QT_QPA_PLATFORM = 'windows'
& $py -I -B -X utf8 verification\desktop32_checks.py $stand --out "$stand\out\d32.json" --screenshots "$stand\out\d32-shots"

# Повтор штатных проверок стенда:
& $py -I -B -X utf8 sv.py --stand $stand --python $py evidence
& $py -I -B -X utf8 sv.py --stand $stand --python $py test
& $py -I -B -X utf8 sv.py --stand $stand --python $py shell
& $py -I -B -X utf8 sv.py --stand $stand --python $py verify build50-rc32-final --pin $pin
& $py -I -B -X utf8 sv.py --stand $stand --python $py contents build50-rc32-final --pin $pin
```

---

## 7. Desktop RC 3.2.1 · исправление Modern Core (F05), запуска и Windows-кандидат (`build51-rc321`)

**Статус:** локальный Windows-кандидат `build51-rc321` собран из `b7e8114919927e9685a22f7876eb7e2c88a80bab` (дерево `6f05735e7ad41396fd28ea6319d9c2d817f64094`, база `74c41d6c`), прошёл самопроверку исходников, `verify`/`contents`/`cycle`/`probe`, обязательные испытания точного `SkynetVS.exe` без подмен (`standalone modern`, `slot modern`, `slot classic`), цикл обновления/отката/повторной установки и видимые проверки Windows QPA. Готов к личной проверке владельцем и независимой приёмке архитектором. Публикация обновления и `main` не затрагивались. [Обезличенные доказательства](evidence/desktop-321-rc.json).

### Исправленные дефекты (до/после базы `74c41d6c`)

- **Единый запуск Core 0.53 (`src/skynet/chat.py`, `src/skynet/ui/pages.py`, `src/skynet/desk.py`):**
  - Classic `Chat` и Modern `CoreChatPage` переведены на единый запускатель `start_core_request` / `core_command` / `core_payload` / `core_environment` / `feed_core_payload` / `verify_core_record`, строго использующий проверенный `Assets.get("chat")` (`py/python.exe -I -S -B -X utf8 worker.py`, без поиска Python в `PATH`, внешней установке или репозитории, с удалением `PYTHONPATH`/`PYTHONHOME`, `cwd=runtime` и отдельным временным каталогом `TMP/TEMP/TMPDIR` на запрос).
  - Контракт `worker.py` подтверждён на стенде: строка `set(payload) != {"question", "reply"}` строго требует явного `"reply": null` на первом запросе.
  - Ответ сопоставляется с активным `req_id`, `process`, `profile_path`, `dialog_id`, `mode == "independent"`, точным `question` и `reply`; отклоняются `technical_error`, неверный JSON/UTF-8, поздние сигналы/таймеры предыдущих запросов и отказ записи SQLite.
  - Введён чисто оперативный `ChatSessionState` (в памяти процесса, без записи черновиков на диск) для передачи черновиков, ожидающих уточнений и отдельно сохранённых неотправленных текстов (`unsent_bar` + «Поменять с полем ввода» без склейки и автоотправки) между диалогами, страницами, Compact ⇄ Expanded, Modern ⇄ Classic и треем при строго одном активном владельце `chat.sqlite3`.
  - Сохранены ограничения Classic (≤ 8000 символов, запрет `\0`, многострочный текст без обрезки) и режим чтения архива `0.8.9`.
- **Разделение занятого профиля и отказа доступа ОС (`src/skynet/profile.py`, `src/skynet/main.py`):**
  - Введён подкласс `ProfileBusyError(PermissionError)`, поднимаемый строго при отказе `msvcrt.locking` на `owner.lock`.
  - Вторая копия на занятом профиле по-прежнему завершается чисто с кодом `2` без окна PyInstaller.
  - Отказ доступа ОС (`PermissionError`, например read-only `owner.lock` или запрет на каталог/файл) завершается отличимым кодом `3` с чистой диагностикой без секретов, без автосброса и без создания обходного профиля.
- **Переключение интерфейса и I06:**
  - Кнопки ручного переключения («Новый интерфейс (3.2)» ⇄ «Прежний интерфейс», трей) меняют окно только на текущий сеанс без автосохранения посторонних настроек и прав записи; режим запуска (`ui_mode`) сохраняется явно кнопкой «Сохранить» в «Настройки» и применяется при запуске без `--ui`. При ошибке инициализации Modern открывается рабочий Classic в том же профиле.
  - I06 проверен в обоих размерах окна (`1280×720` Expanded и `1280×552` Compact): «напомни завтра в 10 проверить сборку» → ввод «послезавтра в 11:00» через обычное поле (без отдельной кнопки «Изменить») до истечения 15 с → 0 записей до согласия → старый `card_id`/`nonce` отклонён → 1 запись после согласия и переоткрытия; отказ и просрочка оставляют 0 записей; «на пятницу в 11» не поддерживается (грамматика не расширялась).

### Результаты проверок (Windows, Qt 6.8.3)

- `check_modern.py` (без `--assets`): база `74c41d6c` **4/12** (`exit=1`) → `b7e81149` **12/12** (`exit=0`).
- `check_modern.py --assets` (реальный Core 0.53): база `74c41d6c` **0/1** (`exit=1`) → `b7e81149` **3/3** (`live_missing`, `live_proved`, `live_durable`, `exit=0`).
- Исходники: `sv.py evidence`, `history`, `test`, `shell`, `experience --reminder-text`, `diagnose --reminder-text`, `desktop31_v2_checks.py` (6/6), `desktop31_v3_timer_checks.py` (5/5), `desktop32_checks.py` (6/6), `desktop321_checks.py` (3/3), серии Астры `i06/{replacement_trials,replacement_trials --race,trials --split guards,host_controls,continuations,withdrawal}` и R41: **PASS**.
- Поставка `build51-rc321`: `verify` (713 файлов), `contents` (совпадение всех модулей с `b7e81149`, без `ui_lab`/`verification`), `cycle`, `probe`: **PASS**.
- **Точный EXE (без подмен `QProcess`/UI/таблиц, без `PYTHONPATH` и репозитория):**
  - Автономная распаковка Modern: `missing → proved`, 2 строки одного диалога, видимое доказательство, 2 строки после переоткрытия, вторая копия `rc=2`, read-only `owner.lock` `rc=3`.
  - Установленный слот Modern (`slot-9173aa07e718` / `slot-a3e9b0681cbf`): `missing → proved`, видимое доказательство, история после переоткрытия.
  - Установленный слот Classic: `missing → proved`, видимое доказательство, история после переоткрытия.
  - Цикл обновления и возврата на одном профиле (`build50-rc32-final → build51-rc321 → rollback build50-rc32-final → restore build51-rc321`, запуск без `--ui`): сохранены `ui_mode="modern"`, `speed=107`, подтверждённое напоминание, личная фраза (`GREET`) и 2 хода чата Core; исходные стенды `DesktopRC-20261217` и `B16-afe96736` не затронуты.
- **Видимая Windows QPA и DPI:**
  - Фактический системный DPI `125%` (`DPR=1.25`, `QT_QPA_PLATFORM=windows`, системные параметры не менялись): проверены `1280×720` и `1280×552` (ответ и доказательство Core, два неотправленных текста после возврата, отказ записи SQLite, исправленное напоминание I06 в полном и компактном видах).
  - Синтетический DPI `100%` (`QT_QPA_PLATFORM=offscreen`, `QT_SCALE_FACTOR=1`, `DPR=1.0`, подписан отдельно): проверены `1280×720` и `1280×552`.

### Памятка владельца · запуск и безопасный откат `build51-rc321` (проверено из чистого PowerShell)

- **Архив:** `D:\SkynetVS-Lab\DesktopRC321-20261217\build51-rc321\SkynetVS.zip` (`190 430 701` байт, SHA-256 `ca38dfcae911d8339896cdb720721cc228d3d9ad3a415c5805af5d419894aeaf`, 713 файлов)
- **EXE:** `SkynetVS.exe`, SHA-256 `b092401730ddd2c9652f22aa481df3497a25da23da129bb0f38d17e007183c12`
- **Подписанная опись (`manifest.json`):** SHA-256 `f7b49837444d6a812caec3656b2a283a9cfb464c4ef3e42dd10c5880c4230d26`
- **Отпечаток нового ключа `build51-rc321` (`--pin`):** `d5c55849c93711a9d27a418493204ab453f5e581020e8a42c4685eeaa622d86f`
- **Отпечаток предыдущей сборки `build50-rc32-final` (`--pin`):** `516d100edff4921ae7aa67abfa1b3f32459dbbfb86a1f26e4fcfaeb9979f0472`
- **Слоты стенда `D:\SkynetVS-Lab\DesktopRC321-20261217`:** активный `slot-a3e9b0681cbf` (`build51-rc321`), предыдущий `slot-06111d6ca19f` (`build50-rc32-final`).

```powershell
# Вариант 1: запуск из установленного проверенного слота через sv.py
Set-Location 'C:\Project\SkynetVS'
$py = 'D:\SkynetVS-Lab\desktop-089\env\Scripts\python.exe'
$stand = 'D:\SkynetVS-Lab\DesktopRC321-20261217'
$pin51 = 'd5c55849c93711a9d27a418493204ab453f5e581020e8a42c4685eeaa622d86f'

& $py -I -B -X utf8 sv.py --stand $stand --python $py verify build51-rc321 --pin $pin51
& $py -I -B -X utf8 sv.py --stand $stand --python $py launch build51-rc321 --pin $pin51 --profile desk-sergey-rc321 --ui modern

# Вариант 2: автономный запуск из распакованной папки (без репозитория и PYTHONPATH)
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
& 'D:\SkynetVS-Lab\DesktopRC321-20261217\standalone-rc321\SkynetVS.exe' --profile desk-sergey-rc321 --ui modern

# Безопасный откат на предыдущую сборку build50-rc32-final (сверьте --from-slot по свежему выводу slots!)
$pin50 = '516d100edff4921ae7aa67abfa1b3f32459dbbfb86a1f26e4fcfaeb9979f0472'
& $py -I -B -X utf8 sv.py --stand $stand --python $py slots
& $py -I -B -X utf8 sv.py --stand $stand --python $py rollback build50-rc32-final --pin $pin50 --from-slot slot-a3e9b0681cbf
```

### Примечания по интерфейсу и ограничениям

- Кнопки переключения («Новый интерфейс (3.2)» ⇄ «Прежний интерфейс» и пункт трея) меняют окно только в текущем сеансе без автосохранения настроек или прав записи. Чтобы открывать новый интерфейс по умолчанию без `--ui`, выберите «Новый интерфейс (3.2)» в «Настройки» и нажмите «Сохранить».
- В карточке напоминания I06 поправки (например, `послезавтра в 11:00`) вводятся прямо в обычное поле команды до истечения исходных 15 секунд; отдельной кнопки «Изменить» нет. Дни недели вроде «на пятницу в 11» в текущей грамматике не поддерживаются.
- **Открытые пункты:** независимая приёмка архитектором/владельцем, живые устройства (микрофон/аудио/реальная запись/чужие окна), проверка свежего клиента Codex/I20, публикация в `main` и на сервер обновлений.

---

## 8. Desktop RC 3.2.1 · исправления F05.1/F05.2/F05.3 и Windows-кандидат `build52-rc321-f05-r2` (база `1c56ccc3` → `c2badb85`)

**Статус:** локальный Windows-кандидат `build52-rc321-f05-r2` собран из `c2badb85f1e085cefb169b45d3fca10a7a64d0b3` (дерево `2898b0ccc173ef4da2ed0802e9599f3cd2cc04a2`, база ревью `1c56ccc3`, промежуточный F05-коммит `b18ed0bc`), прошёл полную самопроверку исходников, независимые тесты архитектора, `verify`/`contents`/`cycle`/`probe`, обязательные испытания точного немокированного `SkynetVS.exe` (`standalone modern`, **финальный активный слот `slot-0f6222bf98df`** в Modern с реальной проверкой F05.2/F05.1 и в Classic), цикл `build51-rc321 → build52-rc321-f05-r2 → rollback build51-rc321 → restore build52-rc321-f05-r2` с запуском без `--ui` и читаемые снимки DPI `125%` и `100%`. Готов к повторной независимой приёмке архитектором и проверке владельцем. Публикация релиза, `main`, сервер обновлений и личные данные не затрагивались. [Обезличенные доказательства](evidence/desktop-321-f05-rc.json).

### Что исправлено сверх `b7e81149` / `1c56ccc3`

- **F05.1 (`src/skynet/chat.py`, `src/skynet/ui/pages.py`):** при отмене активного запроса в момент нажатия «Новый диалог» `Chat.abort` и `CoreChatPage._abort` проверяют владельца редактора по постоянному индексу `self.dialog.data(Qt.UserRole)` (до переключения на новый диалог), сохраняя свежий ввод в поле, прерванный вопрос/уточнение в `unsent_texts`, прежнее уточнение `pending` и чистый новый диалог. Строгая корреляция для успешных ответов сохранена.
- **F05.2 (`src/skynet/ui/pages.py`):** `CoreChatPage.shutdown()` идемпотентна (возвращает управление, если страница уже деактивирована), а после передачи владения очищает устаревший буфер скрытой страницы и блокирует `save_session_state()` при `not self._initialized`. Повторные переходы Modern ⇄ Classic без открытия «Спросить Core» больше не возвращают старый черновик после правки, очистки или отправки.
- **F05.3 (`src/skynet/chat.py`, `src/skynet/ui/pages.py`):** `verify_core_record` различает отсутствие ключа `reading.reply` и явный `null`, проверяет структуру всех объектов для вкладок подробностей (`_core_details`) до записи в SQLite и обрабатывает `RecursionError`. Для старой повреждённой строки в истории `saved_core_details` выводит локальное сообщение, очищает вкладки 1–3, не изменяет БД и не вызывает исключений Qt.
- **Кодировка диагностики доступа (`src/skynet/main.py`):** при перенаправленном `stderr` `_report_access_denied` перенастраивает поток на `utf-8`, сохраняя читаемую кириллицу при `rc=3` (`0` символов замены) и прежний чистый выход `rc=2` для второй копии.
- **Производственный дефект переключения Modern ⇄ Classic, пойманный на реальном EXE (`src/skynet/ui/window.py`, коммит `c2badb85`):** `ExpandedWindow.install_production_pages()` удалял заглушки `diagnostics` и `settings` через `deleteLater()`, но оставлял ссылки на `self.diag_view`, `self.btn_save_settings` и `self.settings_feedback`; после срабатывания `DeferredDelete` повторное переключение Classic → Modern падало с `RuntimeError: Internal C++ object (QPlainTextEdit) already deleted`. Ссылки очищаются до `deleteLater()`, добавлена защита и регрессия с принудительным `QEvent.DeferredDelete` в `verification/desktop321_checks.py`.

### Результаты до / после и проверка точного EXE (`build52-rc321-f05-r2`)

| Проверка | До (`1c56ccc3` / `build51`) | После (`c2badb85` / `build52-rc321-f05-r2`) |
|---|---:|---:|
| `check_f05_sequence.py` (Windows QPA) | 9/24 (`exit=1`) | **24/24 (`exit=0`)** |
| `check_f05_sequence.py` (offscreen `1.0` и `1.25`) | — | **24/24 и 24/24 (`exit=0`)** |
| `check_f05_desktop.py` (Windows QPA) | 0/3 (`exit=1`) | **3/3 (`exit=0`)** |
| `check_modern.py` (синтетика + `--assets` реальный Core 0.53) | 12/12 и 3/3 | **12/12 и 3/3 (`exit=0`)** |
| `desktop321_checks.py` (включая `f05_review_regressions` и `DeferredDelete`) | 3/3 (без F05-ревью) | **4/4 (`exit=0`)** |
| `perm_denied_stderr` (`rc=3`, read-only `owner.lock`) в реальном EXE | 109 символов замены (`U+FFFD`) | **Читаемый UTF-8, `0` символов замены** |
| Реальный EXE Modern → Classic → Modern(без чата) → Classic (F05.2) | Падение `RuntimeError` / откат | **Пройдено (`draft-A → draft-B → draft-B`)** |
| Читаемость снимков синтетического DPI `100%` (`DPR=1.0`) | Квадраты вместо текста | **Читаемая кириллица (`QT_QPA_FONTDIR=C:\Windows\Fonts`) + кадр ответа Core до Details** |

- **Исходники:** `sv.py evidence`, `history`, `test` (`ok 161980`, `p95 8.5172 ms`), `shell` (`R40` 15 подписей), `experience --reminder-text`, `diagnose --reminder-text`, `desktop31_v2_checks` (6/6), `desktop31_v3_timer_checks` (5/5), `desktop32_checks` (6/6), `desktop321_checks` (4/4): **PASS**.
- **Поставка `build52-rc321-f05-r2`:** `verify` (713 файлов), `contents` (`contents-bdb6d8e57053.json`), `cycle` (`desk-cycle-22139d9a24def3a7ba3a7686.json`), `probe` (`desk-probe-932702c26f.json`): **PASS**.
- **Точный немокированный `SkynetVS.exe` (`d054e23fe0b5a95a36a1211e1980b994beb93ca351096fe1a263a9a654274477`, без `PYTHONPATH`):**
  - Автономная распаковка Modern (`standalone-rc321-f05-r2`): `missing → proved`, 2 строки одного диалога, видимое доказательство, 2 строки после переоткрытия, вторая копия `rc=2`, read-only `owner.lock` `rc=3` с чистой кириллицей UTF-8 (`0` символов замены).
  - **Финальный активный слот `slot-0f6222bf98df` (после восстановления)** Modern: `missing → proved`, видимое доказательство, 2 строки после переоткрытия, **реальная проверка F05.2** (`draft-A-modern-f052` → Classic `draft-B-classic-f052` → Modern без чата → Classic `draft-B-classic-f052` → Modern `draft-B-classic-f052`, `pass: true`), **живая попытка F05.1** (успела отменить Core в полёте до ответа: `rows_before=2`, `rows_after=2`, `cancelled_in_flight=true`, новый диалог пуст; детерминированная проверка с паузой и обменом обоих текстов закреплена в `check_f05_sequence.py` 24/24 и `desktop321_checks.py`).
  - **Финальный активный слот `slot-0f6222bf98df`** Classic: `missing → proved`, видимое доказательство, 2 строки после переоткрытия.
  - **Непрерывность при обновлении/откате/повторной установке** (`build51-rc321 → build52-rc321-f05-r2 → rollback build51-rc321 → restore build52-rc321-f05-r2`, запуск `slot-0f6222bf98df` **без `--ui`**): открылся Modern UI, сохранены `ui_mode="modern"`, `speed=109`, напоминание «проверить сборку», личная фраза (`GREET`) и 2 хода чата Core (`missing → proved`). Исходные стенды `DesktopRC321-20261217`, `DesktopRC-20261217` и `B16-afe96736` не затронуты.
- **Читаемые снимки DPI (проверены визуально):** 6 снимков реального Windows QPA `125%` (`DPR=1.25`, системные настройки не менялись) и 3 снимка синтетического DPI `100%` (`offscreen`, `QT_QPA_FONTDIR=C:\Windows\Fonts`, `QT_SCALE_FACTOR=1`, `DPR=1.0`, подписаны отдельно), включая кадры с полным ответом Core до открытия подробностей (`*_core_reply_before_details_1280x720.png`).

### Памятка владельца · запуск и безопасный откат `build52-rc321-f05-r2` (проверено из чистого PowerShell)

- **Стенд:** `D:\SkynetVS-Lab\DesktopRC321-F05-20261217`
- **Архив:** `D:\SkynetVS-Lab\DesktopRC321-F05-20261217\build52-rc321-f05-r2\SkynetVS.zip` (`190 430 163` байт, SHA-256 `d9ad2fd40b8a5940a3749e7e1b8baae7a0e2609c01754ada81463032b6a23e8d`, 713 файлов)
- **EXE:** `SkynetVS.exe`, SHA-256 `d054e23fe0b5a95a36a1211e1980b994beb93ca351096fe1a263a9a654274477`
- **Подписанная опись (`manifest.json`):** SHA-256 `0163c6921a74a76abe2b50188250776e0c06f75efaff0b4331cd3ceef46900ca`
- **Отпечаток тестового ключа `build52-rc321-f05-r2` (`--pin`):** `58116e05c17963a4a87c25b820aff6c6160253979da6ad5daefc8c46b5562d6e`
- **Отпечаток предыдущей сборки `build51-rc321` (`--pin`):** `d5c55849c93711a9d27a418493204ab453f5e581020e8a42c4685eeaa622d86f`
- **Слоты стенда:** активный `slot-0f6222bf98df` (`build52-rc321-f05-r2`), предыдущий `slot-ff84f3bdcb1a` (`build51-rc321`).

```powershell
# Вариант 1: проверка и запуск из установленного финального слота через sv.py
Set-Location 'C:\Project\SkynetVS'
$py = 'D:\SkynetVS-Lab\desktop-089\env\Scripts\python.exe'
$stand = 'D:\SkynetVS-Lab\DesktopRC321-F05-20261217'
$pin52 = '58116e05c17963a4a87c25b820aff6c6160253979da6ad5daefc8c46b5562d6e'

& $py -I -B -X utf8 sv.py --stand $stand --python $py verify build52-rc321-f05-r2 --pin $pin52
& $py -I -B -X utf8 sv.py --stand $stand --python $py launch build52-rc321-f05-r2 --pin $pin52 --profile desk-sergey-rc321-f05 --ui modern

# Вариант 2: автономный запуск без репозитория и PYTHONPATH
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
& 'D:\SkynetVS-Lab\DesktopRC321-F05-20261217\standalone-rc321-f05-r2\SkynetVS.exe' --profile desk-sergey-rc321-f05 --ui modern

# Безопасный откат на build51-rc321 (сверьте --from-slot по свежему выводу slots!)
$pin51 = 'd5c55849c93711a9d27a418493204ab453f5e581020e8a42c4685eeaa622d86f'
& $py -I -B -X utf8 sv.py --stand $stand --python $py slots
& $py -I -B -X utf8 sv.py --stand $stand --python $py rollback build51-rc321 --pin $pin51 --from-slot slot-0f6222bf98df
```

- **Разграничение:** выше зафиксирована самопроверка исполнителя (Antigravity); повторная независимая приёмка архитектором и владельцем открыта.

---

## 9. Desktop 0.9.0 Lab (R36 · Modern UI по умолчанию, контур обновлений канала Lab и кандидат `build54-lab-090-final`)

**Статус:** релизный кандидат канала `Lab` `build54-lab-090-final` (`Desktop Preview 0.9.0`) собран из чистого коммита исходников `696fac360260fa31b360609c8c9c0600ac5a3626` (дерево `5fa056869a6a30348ffbdd4619f4f3e41c9eb23c`, база этапа `c5bcbd65b50e073b3f142c03fa0afd452fe2ed76`) на изолированном стенде `D:\SkynetVS-Lab\Desktop090-Lab-20261217`. Пройдены полный набор `sv.py`, модульные и Qt-регрессии R36 и Modern UI, а также **два полных цикла обновления и отката `0.8.9 Lab → 0.9.0 → откат 0.8.9 → 0.9.0`** на реальных `SkynetVS.exe` внутри изолированного макета установки `D:\SkynetVS-Lab\Desktop090-Lab-20261217\mock-lab-final` без потери профиля и при 100% побайтовой неизменности всех файлов `0.8.9`. Живая установка владельца, живой сервер обновлений `127.0.0.1:38742`, закрытый ключ `lab.dpapi` и ветка `main` не затрагивались. Публикация на локальный сервер обновлений `127.0.0.1:38742` ожидает явного подтверждения владельцем версии `0.9.0`, канала `Lab` и SHA-256 пакета. [Обезличенные доказательства](evidence/desktop-090-lab-r36.json).

### Архитектура и ключевые решения 0.9.0 Lab (R36)

1. **Совместимость установленного режима `Lab` и стенда `D:\SkynetVS-Lab` (`src/skynet/lab_release.py`, `lab_updates.py`, `lab_runtime.py`, `main.py`, `profile.py`):**
   - Поддержан полный протокол установленного канала `Lab` из `0.8.9`: мьютекс канала `Local\SkynetVS.Desktop06.lab`, события `Local\SkynetVS.Desktop.Manager.<sha256_profile>` и `Local\SkynetVS.Desktop.<sha256_profile>` (с раскрытием активного окна при повторном запуске), супервизор слотов `run_manager` (`active.json`, `manager.jsonl`) и воркер `--desktop-worker <link>` (`--preflight` → `probe-ok` без открытия микрофона и окон, `ready`, `request.json` `install`/`rollback`, `stop` → `handoff` либо `closing`, строгий порядок освобождения `Host.close()` / `owner.lock` → `mark_exit` → `ProfileInstance.close()`).
   - **Изоляция профиля B для 100% безопасного отката на `0.8.9`:** в установленном режиме внутри `%LOCALAPPDATA%\SkynetVS-Profiles\lab\<Name>` выделяется контейнер `<Name>\desktop-b\` (`active-profile.json`, `foundation-desk-default`, `foundation-desk-089-<24hex>`, `exports-*`, `tmp`), при этом `LOCALAPPDATA` не затирается (сохраняя доступ к общим `%LOCALAPPDATA%\SkynetVS-Packages\lab` и `%LOCALAPPDATA%\SkynetVS-Models\lab\<VERSION>`), а файлы `0.8.9` в корне `<Name>\` никогда не модифицируются.
   - В стендовом режиме (`sv.py` на `D:\SkynetVS-Lab`) полностью сохранены корень `D:\SkynetVS-Lab`, изоляция `scratch = lab / "local"` и дефолт `ui_mode="classic"` для запиненного `sv.py packaged-apps`.
2. **Единый архив `SkynetVS.zip` (`ops/package.py`, `src/skynet/assets.py`):**
   - Ресурсы размещены в `_internal/assets`, удаляются PEP-440 `.dist-info` с символом `!`, в `_internal/desktop-build.json` записываются точные `commit`, `tree`, `channel="lab"`, `install_protocol=2`, `profile_schema=1`, `version="Desktop Preview 0.9.0"`, а записи ZIP упаковываются под префиксом `SkynetVS/` без directory entries. `ops/package.py:verify()` прозрачно поддерживает как новый префикс `SkynetVS/`, так и исторические стендовые пакеты (`build21`, `build22`, `build48`, `build49`), поэтому один и тот же `SkynetVS.zip` проходит `sv.py verify/contents/cycle/probe/packaged-apps` и `0.8.9` `inspect_archive`/`sign_release.py` без перепаковки и смены SHA-256.
3. **Релизные функции Modern UI (`src/skynet/ui/`, `desk.py`, `sound.py`, `transfer.py`, `host.py`):**
   - **Modern UI по умолчанию в установленном режиме:** при отсутствии явного `"ui_mode"` в `settings.json` установленный режим открывает Modern UI (`"SkynetVS Desktop 0.9.0 Lab"`), сохраняя переключатель `Modern ⇄ Classic` на сеанс (без записи черновиков по F06) и постоянную настройку «Интерфейс при запуске» в обоих интерфейсах.
   - **Панель «Обновления и откат · канал Lab» (`DiagnosticsPage` в `QScrollArea` + быстрый переход из `SettingsPage`):** фоновая проверка `http://127.0.0.1:38742/v1/lab/release.json` и загрузка (дельта `SKYZIP1\0` либо полный ZIP с прогрессом и отменой), проверка Ed25519 подписи запиненным ключом `KEYS["lab"]` (`dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97`) и SHA-256, установка в слот с перезапуском и откат на предыдущую версию под защитой pre-flight busy guards.
   - **Мастер импорта из `0.8.9` в 1 клик с предпросмотром (`SettingsPage`):** автообнаружение родительского профиля `0.8.9 Lab`, предпросмотр настроек, переносимых/исключённых напоминаний, диалогов Core 0.53 и плашки R34, идемпотентный импорт `transfer.install_folder` без изменения исходных файлов `0.8.9` с переключением `active-profile.json`.
   - **Кнопка «Обучить на этой фразе» (`CommandsPage` → `LearningPage`):** отображается для допустимых непринятых фраз (`unsupported` / `DRAFT`), переносит текст без перезаписи непустого черновика и **строго без предварительного выбора смысла** (`meaning_combo = None`, подсказка NLU только справочно), сохранение урока идёт через отдельное подтверждение `ASK` (`code="learn"`) → `LEARNED` без выполнения действия.
   - **Живой индикатор уровня сигнала микрофона (`sound.pcm_level` + `MicLevelMeter`):** без изменения 3-польного `VoiceState` (`indication.py`), со строгим двойным шлюзом R40 (`> 0` только при активном `worker` и `Mic` в `ADDRESS/COMMAND/INTERRUPT`; строго `0.0 / -60 дБ` при `OFF`, ACK «Слушаю.», `Core.SPEAKING`, `OPENING`, `REVOKING`, `CLOSING`, `ERROR`, `UNKNOWN`) и сохранением волны `Orb` при `Core.SPEAKING` (`orb.set_level(None)`).
   - **Исправление `Host.confirm`/`decline` (`src/skynet/host.py`):** пойман и устранён на `sv.py disputes` пропуск сброса `self._review = None` при вызове `confirm`/`decline` без активного `self.pending`.

### Паспорт финального пакета `build54-lab-090-final` и результаты испытаний

- **Стенд:** `D:\SkynetVS-Lab\Desktop090-Lab-20261217` (активный слот `slot-5416288264bc`, предыдущий `slot-7031c52d4326`; слоты базового `B16-afe96736` `slot-313507a12468` / `slot-cb651611a285` неизменны)
- **Исходники сборки:** коммит `696fac360260fa31b360609c8c9c0600ac5a3626`, дерево `5fa056869a6a30348ffbdd4619f4f3e41c9eb23c`
- **Архив `SkynetVS.zip`:** `190 787 290` байт (`687` файлов), SHA-256 `5792d505ab9073d9f12324cc40db3b7253950f9f969422fa2f6cb9faa088037a`
- **`SkynetVS.exe`:** `5 446 201` байт, SHA-256 `584ed0e8742129a56be130854cb1c64fb2b0216a30d942406a9ccbe30e9fd2d1`
- **`manifest.json`:** `94 557` байт, SHA-256 `d7ae83611d2f00fe4af911a2c088e62c9143dc9439d84473989b807b3db83496`
- **Отпечаток тестового ключа стенда (`--pin`):** `2925986ff2d945a11d9b3d3c4b64ac39d2f703a1e02f4b0c50c6bb672d29de7e`
- **Проверки исходников и стенда (`rc=0`):** `r36_unit_checks.py`, `modern_release_checks.py` (5/5), `check_modern.py` (12/12 + 3/3 Core 0.53), `check_f05_sequence.py` (24/24), `check_f05_desktop.py` (3/3), `desktop32_checks.py` (6/6), `desktop321_checks.py` (4/4), `sv.py doctor`, `test` (`ok 161980`), `experience/diagnose --reminder-text`, `shell`, `history`, `migration`, `continuity`, `disputes`, `recovery`, `evidence`, а на `build54-lab-090-final` — `restore`, `verify`, `contents` (`contents-fafc8189da90.json`), `cycle` (`desk-cycle-228e9730e8bf8ad96998d08e.json`), `probe` (`desk-probe-34871358d8.json`), `packaged-apps` (`packaged-apps-2ddf58d4ed5945b0.json`) и `lab_updates.inspect_archive`.
- **Два полных цикла `0.8.9 Lab ⇄ 0.9.0` на реальных EXE (`verification/lab_089_mock_cycles.py`, макет `mock-lab-final`):** 6 запусков реальных `SkynetVS.exe` (`0.8.9 → 0.9.0 → откат 0.8.9 → 0.9.0 → откат 0.8.9 → 0.9.0`), 5 проверок `--preflight`, `0` откатов/сбоев, `0` осиротевших процессов; в `0.9.0` по умолчанию открывается Modern UI, все 22 файла профиля `0.8.9` и `SkynetVS-Models` побайтно неизменны на всех 6 шагах, импортированные данные `0.8.9` и новые данные B (напоминание, личная фраза, живой ход чата, настройки) полностью сохранены после обоих откатов и повторных обновлений.

---

## 10. Desktop 0.9.1 Lab (Шаги 1А + 1Б · UI 2.0, сохранение `"user_prefs"`, 0 модалок в `pages.py`, контекстное меню и глобальный хоткей, финальный кандидат `build55-lab-091`)

**Статус:** финальный релиз-кандидат канала `Lab` **`build55-lab-091`** (`Desktop Preview 0.9.1`) собран из чистого коммита исходников `306231a773ae48576d38c4467ce27e657ff16496` (дерево `37da1fe8f550a721aae7e4bfc548c00d963b1410`, база Шага 1А `e971e2883c22fec50f872ce421a059a1e5c52e07`) на новом изолированном стенде `D:\SkynetVS-Lab\Desktop091-Lab-20261217`. Пройдены полный набор регрессий исходников (`desktop091a_checks`, `desktop091b_checks`, `desktop32_checks`, `desktop321_checks`, `modern_release_checks`, `r36_unit_checks`, `sv.py test`/`shell`/`history`/`disputes`/`migration`/`continuity`/`recovery`/`evidence`/`experience --reminder-text`), проверки реального EXE (`verify`, `restore`, `contents`, `cycle`, `probe`), визуальный аудит 4 скриншотов UI 2.0 и **полный изолированный цикл обновления и отката `0.9.0 → 0.9.1 → откат 0.9.0 → 0.9.1`** на реальных `SkynetVS.exe` (`verification/lab_091_mock_cycles.py`, макет `mock-lab-091`) с подтверждением сохранности профиля, всех 14 ключей `"user_prefs"` и 100% побайтовой неизменности 22 файлов `0.8.9`. Живая установка владельца, `B16-afe96736`, сервер `127.0.0.1:38742`, ключ `lab.dpapi` и ветка `main` не затрагивались; публикация и `git push` заблокированы до независимой приёмки Архитектором и явного подтверждения SHA-256 владельцем. [Обезличенные доказательства](evidence/desktop-091-lab.json).

### Ключевые изменения Шага 1Б (`0.9.1` UI 2.0)

1. **Сохранение настроек владельца между перезапусками (`"user_prefs"`) и озвучивание из коробки (`src/skynet/desk.py`, `main.py`):**
   - Вызов `settings(path)` с `ergonomic=False` по умолчанию по-прежнему сбрасывает `SESSION_OPTIONS` в `False` и игнорирует неизвестные ключи JSON (100% обратная совместимость `sv.py probe` / `migration` / `0.9.0`).
   - В Modern UI / установленном режиме (`settings(path, ergonomic=True)`, `load_ergonomic_prefs`, атомарный `Desktop.save_user_prefs` по R39 с сохранением F06-изоляции страниц) сохраняются и восстанавливаются `spoken_mode`, `spoken`, `network`, `interrupt`, `finish_phrase`, `system`, `capture`, `record_mic`, `loopback`, `tray`, `compact_mode`, `compact_pos` (с клампом в текущую `workarea`), `global_hotkey` и `imported_089`. Единственный флаг, остающийся строго сессионным ради защиты от случайностей (поверх карточки Уровня 2), — `recycle`.
   - В установленном режиме Modern UI при отсутствии ранее сохранённого `spoken_mode` (`not has_explicit_spoken_mode`) автоматически включается озвучивание из коробки (`spoken_mode = "always"`, `spoken = True`). Быстрые переключатели (`🔊`, режим спутника, перетаскивание сферы) обновляют `"user_prefs"` атомарно без сброса текущих настроек и без отмены активных решений/фоновых операций.
2. **Работа на вкладках без переброски в «Команды» и 0 модалок в `src/skynet/ui/pages.py`:**
   - В `policy == "ergonomic"` действия на страницах «Напоминания», «Обучение» и «Окна и запись» выполняются на месте без переключения на `"commands"` (при сохранении `DecisionCard` в `strict_lab`).
   - Из `src/skynet/ui/pages.py` удалены все `QMessageBox`/`QDialog`/`QInputDialog` (оставлен только явный `QFileDialog.getSaveFileName(self, ...)` по кнопке `[Сохранить как…]`):
     - `LearningPage`: прямое сохранение уроков (`Host.draft(..., direct_owner=True)` / `Console.invoke("teach_direct", ...)`) без лишнего `ASK` и отзыв в 1 клик с инлайн-кнопкой `[↩ Восстановить]`.
     - `WindowsRecordingPage`: карточка «Библиотека записей профиля», безмодальный `[Сохранить в папку экспорта]` через штатный `port.export_*` с инлайн-прогрессом `WAITING`, `[Сохранить как…]`, а также диктовка/снимки/открытие папки без ухода со страницы.
     - `LabUpdatePanel`: заметная инлайн-панель подтверждения установки/отката с `[Подтвердить и перезапустить]` и `[Отмена]`.
     - `DiagnosticsPage`: встроенная инлайн-сверка `UNKNOWN`-записей очереди напоминаний и спорных эффектов `port.uncertain()` с чекбоксом и `[Закрыть спор без повтора]`.
3. **Визуальная переработка UI 2.0, контекстное меню и глобальный хоткей (`window.py`, `pages.py`, `theme.py`, `compact.py`, `desktop_shell.py`, `hotkey.py`):**
   - Чистая шапка (`btn_interrupt` скрыт в покое, `btn_mode` перенесён в «Настройки» и контекстное меню сферы) и сайдбар (резервная кнопка `btn_classic_ui` перенесена в нижнюю карточку «Диагностики»).
   - Вкладка «Команды»: сфокусированная прокручиваемая лента карточек диалога `CommandFeed` с приветственными примерами, бейджами статуса, выделяемыми `QLabel` без видимых серых `QPlainTextEdit` и быстрыми действиями/обучением на свежей карточке.
   - Вкладка «Напоминания и таймер»: крупный `TimerHero` (`ММ:СС`/`ЧЧ:ММ:СС`), пресеты `[1/5/10/15/30 мин]`, инлайн-подтверждение замены активного таймера, быстрое создание напоминания с чипами и богатые карточки строк с `[✓ Прочитано]`, `[✕ Удалить]` и `[↩ Восстановить]`.
   - Вкладка «Спросить Core»: пузыри сообщений (**Вы** / **Core 0.53**) с `[Копировать ответ]` и свёрнутым по умолчанию блоком `▸ Доказательство и сертификат` (полная сохранность F05.1/F05.2/F05.3).
   - Вкладка «Настройки»: 4 логические карточки и сворачиваемый `Import089Wizard` с сохранением флага `imported_089`.
   - Компактная сфера: стилизованное контекстное меню (ПКМ по сфере 74×74 и шапке карточки) и безопасный глобальный хоткей Windows `Ctrl+Shift+Space` (`src/skynet/ui/hotkey.py` через `QAbstractNativeEventFilter` + `RegisterHotKey`/`UnregisterHotKey`, управляемый из «Настроек», с мягкой обработкой занятой комбинации и гарантированным освобождением при выходе).

### Паспорт финального пакета `build55-lab-091` и сводка испытаний

- **Стенд:** `D:\SkynetVS-Lab\Desktop091-Lab-20261217` (активный слот `slot-c9f467a186e6`; базовые слоты `B16-afe96736` `slot-313507a12468` / `slot-cb651611a285` неизменны)
- **Исходники сборки:** коммит `306231a773ae48576d38c4467ce27e657ff16496`, дерево `37da1fe8f550a721aae7e4bfc548c00d963b1410`
- **Архив `SkynetVS.zip`:** `190 893 057` байт (`687` файлов), SHA-256 `e11ca2d5000feafaf2d4e6318643e019eb7c7cd8d5ce333454115219a34f81d9`
- **`SkynetVS.exe`:** `5 551 412` байт, SHA-256 `11086dac88ae619069e8047eeda8ebf8d57673162d209278676499148a1411b0`
- **`manifest.json`:** `94 652` байт, SHA-256 `9dcd22e524c16a2f42980b9b50d049d8a4c795421d8efff76a470a9516987d7c`
- **Отпечаток тестового ключа стенда (`--pin`):** `259a3a6212404ee3b32827554c9f56b537b6514b12834694e428edea0847f22c`
- **Проверки исходников и стенда (`rc=0`):** `desktop091b_checks.py` (6/6, 0 модалок, 0 обрезаний на `1280×720`/`1280×552` и DPI `100%`/`125%`, Windows QPA и offscreen), `desktop091a_checks.py` (7/7), `desktop32_checks.py` (6/6), `desktop321_checks.py` (4/4), `modern_release_checks.py` (5/5), `r36_unit_checks.py`, `sv.py test` (`ok 161980`, `p95 7.9154 ms`), `shell` (`R40` 15 подписей), `history`, `disputes`, `migration`, `continuity`, `recovery`, `evidence`, `experience --reminder-text`, а на `build55-lab-091` — `verify`, `restore`, `contents` (`contents-ce9e7d2da61b.json`, `skynet.ui.hotkey` в `PYZ.pyz`, без `ui_lab` и `verification`), `cycle` (`desk-cycle-67534ea6c7f5df56232afc66.json`), `probe` (`desk-probe-0bd4ec46e7.json`).
- **Полный цикл `0.9.0 → 0.9.1 → откат 0.9.0 → 0.9.1` на реальных EXE (`verification/lab_091_mock_cycles.py`, макет `mock-lab-091`):** 4 чистых запуска `SkynetVS.exe` (`rc=0`), 3 проверки `--preflight`, `0` откатов/сбоев/осиротевших процессов, Ed25519 + SHA-256 загрузка по локальному HTTP, сохранность профиля и всех 14 ключей `"user_prefs"` при `recycle=False` и 100% побайтовая неизменность всех 22 файлов `0.8.9` на каждом шаге.
- **Публикация в канал `Lab` (`http://127.0.0.1:38742/v1/lab/`, по подтверждению владельца):** пакет `build55-lab-091` (`e11ca2d5000feafaf2d4e6318643e019eb7c7cd8d5ce333454115219a34f81d9`, `190 893 057` байт) подписан штатным ключом канала (`release.json` SHA-256 `b6da1a814e1a8a178b285f352b70481c92b3d1c9e2c2c27bb23f0dfefd4d7182`, срок до `2027-01-16T18:37:54+00:00`), собрана и проверена sidecar-дельта `0.9.0 → 0.9.1` (`5 933 016` байт, SHA-256 `62d302558385041292a8bfb8e539bc5ea5d834d904dae6ca5c6f0c2f5e09cedd`, `184 971 938` сжатых байт переиспользовано), активирован неизменяемый каталог `catalog-0.9.1-e11ca2d5000f` (`skynetvs-updates-1` `healthy`, `c33aeeb4650a`), пройдены HTTP-проверка подписи, скачивания ZIP/дельты/малой Vosk и живая реконструкция дельты; каталог `catalog-0.9.0-5792d505ab90` и `deploy\updates-0.9.0-5792d505ab90\updates.yaml` сохранены неизменными для отката (`D:\SkynetVS-Lab\publish-lab-091-e11ca2d5000f\published.json`).






