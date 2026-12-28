# Карта Проекта SkynetVS (`codex/architecture-v2`)

Инженерная карта слоёв `src/skynet/`, `ops/` и `verification/`. Для поэтапной загрузки контекста (`Staged Loading 2.0`, `< 100–150 мс`) перед задачей используйте [ops/context.py](../../ops/context.py):

~~~powershell
.\.venv\Scripts\python.exe -I -S -B ops/context.py --list
.\.venv\Scripts\python.exe -I -S -B ops/context.py <domain>
.\.venv\Scripts\python.exe -I -S -B ops/context.py --files <path1> [path2 ...]
.\.venv\Scripts\python.exe -I -S -B ops/context.py --heading <поиск>
.\.venv\Scripts\python.exe -I -S -B ops/context.py --changed [--strict-frozen]
.\.venv\Scripts\python.exe -I -S -B ops/context.py --validate
~~~

Базовые инварианты:
- Единый координатор — `Host` (`src/skynet/host.py`) поверх `ActionBroker` / `ActionAuthority` (`A2`). Голос и UI дают только предложение; успех озвучивается после квитанции; отказы терминальны; `UNKNOWN` запрещает повтор.
- Две политики `Host`: `strict_lab` (эталон `build49` / `0.8.9`, 100% регрессия) и `ergonomic` (Modern UI 3.0 + `NLU v2`, Уровни 0/1 авто, Уровень 2 строго через `ASK`).
- `43` навыка `Windows.skills` / `53` всего (`51` класс в [parity.md](../desktop/parity.md)); `R42` запрещает подкаталоги и `.log` внутри `foundation-*` (кэш TTS — `tts-cache-<profile>`, runtime-логи и настройки голоса/туннелей — `runtime-<profile>`, экспорт уроков — `exports-<profile>`).

---

## 1. Замороженное ядро и 14 неприкасаемых путей (`0` байт diff)

Канонический машинный список — поле `"frozen_paths_14"` в [manifest.json](manifest.json) (автоматически проверяется `ops/context.py --changed --strict-frozen` и `--validate`). Не менять без отдельного архитектурного решения и пересмотра пинов `verification/audit.py`:

| № | Путь | Основание заморозки | Что сломается |
|---|---|---|---|
| 1 | `src/skynet/kernel` (`__init__.py`, `action_authority.py`, `action_broker.py`, `action_contract.py`, `coordinator.py`, `journal.py`, `language.py`, `timer.py`) | Ядро `A2`, границы действий и журнал квитанций | `audit.py:package()`, `sv.py test`, `sv.py replay` |
| 2 | `src/skynet/win32.py` | Жёсткий пин `R38` (`R38_REVIEW_ADAPTER`, `final_check`, `close_guard`) | `audit.py:package()`, `audit.py:close_guard()` |
| 3 | `src/skynet/search.py` | Жёсткий пин `frames_transfer()` | `audit.py:frames_transfer()` |
| 4 | `src/skynet/language.py` | Пин `frames_transfer()` + `161 980` кейсов `sv.py test`; новая `ergonomic`-логика живёт в `src/skynet/nlu/` | `audit.py:frames_transfer()`, `sv.py test` |
| 5 | `src/skynet/targets.py` | Базовое разрешение целей `0.8.9` (`strict_lab`) | `sv.py targets`, `sv.py test` |
| 6 | `src/skynet/entities.json` | Эталонный словарь сущностей `0.8.9` | `sv.py test`, `sv.py targets` |
| 7 | `src/skynet/resources.json` | Пин ассетов и `media_check.exe` в `audit.py:package()` | `audit.py:package()` |
| 8 | `src/skynet/corpus_keys.json` | SHA-256 исключения корпуса `798` примеров | `audit.py:package()`, `sv.py migration` |
| 9 | `verification/intents.json` | Эталонный корпус `51` класса (`798` примеров) | `audit.py:language()`, `audit.py:task_register()` |
| 10 | `verification/nlu_recipe.json` | Пин рецепта базового классификатора `0.8.9` | `audit.py:language()` |
| 11 | `ops/fit.py` | Пин тренера базовой модели `0.8.9` | `audit.py:language()` |
| 12 | `src/skynet/desk.py` | Классический `Desktop` (`strict_lab`/`Classic` UI, пины `R39`/`R40`) | `audit.py:package()`, `desktop321_checks.py` |
| 13 | `src/skynet/chat.py` | Эталонный чат `Core 0.53` (`F05`, пин `F05_CHAT`) | `audit.py:desktop_state()`, `F05` |
| 14 | `src/skynet/nlu/weights_v2.json` | Детерминированные веса `sv-nlu-v2` (`d19babd3...`), пин `NLU_V2` | `audit.py:package()`, `desktop0917_checks.py` |

---

## 2. Слои кода `src/skynet/`

### 2.1. Интеллект, язык и локальные контуры `src/skynet/nlu/` (`17` `.py` + `2` `.json`)
- `src/skynet/nlu/` — **офлайн-контур `NLU v2` (Система 1) и локальный диалоговый движок `Cognitive Core v2` (Система 2, `0` полномочий мутации ОС)**:
  - `__init__.py` — публичный экспорт подпакета `skynet.nlu`;
  - `asr_heal.py` — лексический анти-шум малого Vosk (`heal_vosk_command_text`, вкл. контекстное лечение `«записи, Край»` → `«запись экрана»`), фонетический доводчик `PCAppIndex`, глагольное лечение `Parakeet V3` и автолечение `Readings.alternatives` (`resolve_vosk_readings_v2`, `SequenceMatcher >= 0.78`, Level-2 `ASK` guard);
  - `morphology.py` — морфология, вводные/модальные обёртки, инверсии `OV -> VO`, относительная громкость и громкость музыки (`«приглуши/прибавь музыку»`), точное разведение окна/плеера `Яндекс[. -]Музыки` (`OPEN_APP`/`CLOSE_APP` vs `MUSIC_PLAY`/`MUSIC_PAUSE`), лаконичные голосовые команды записи/остановки экрана (`START_SCREEN_RECORDING`/`STOP_RECORDING`), голосовой вызов шпаргалки `HELP_CAPABILITIES` (`help_drawer`), доли времени и половины часа, фонетический `DevTunnel` (`адрес(а) а?портов`), щит отрицаний (`CanonicalCommand`, `canonicalize_ergonomic_command`);
  - `chains_v2.py` — Умная очередь 2.0, `Partial Chain Honesty` и распределённый глагол на `2–4` ПО (`split_ergonomic_chain_v2`, `ChainSegmentResult`, `ChainParseResult`);
  - `app_atlas.py`, `app_atlas_data.json` — встроенный Атлас `396` ПО (`122` игры + `274` программы, включая `Eclipse IDE` JVM) и stdlib-сканер `PCAppIndex` (`0` дочерних процессов, маршрут `dyn:<key>`);
  - `model_v2.py`, `weights_v2.json` — классификатор `sv-nlu-v2` (`LinearSVC + Sigmoid CV3`, `39` классов, `Slot Binding Gate`, `0` runtime-зависимости от `sklearn`);
  - `context_v2.py` — контекстная память диалога `60 с` (анафора с `ASK` Ур.2, эллипсис погоды, коррекция параметров, «ещё»);
  - `scenarios_v2.py` — личные голосовые сценарии-макросы (`2–10` шагов, `runtime-*/scenarios_v2.json`, сводное подтверждение закрытия);
  - `lesson_export_v2.py` — мост экспорта одобренных уроков `.exe -> JSON` (`sv-approved-lessons-v1`, `memory.verify`, `revoked_ids`, DLP `0` путей/секретов, `payload_sha256`);
  - `devtunnel_v2.py` — нативный `SkynetVS Tunnel Manager` (`DevTunnelManager`, `shell=False`, умный GitHub-вход, защита чужих PID/портов/Public ACL, ротация `20` логов, `runtime-*/devtunnels`);
  - `tts_local_v2.py`, `tts_norm_ru.py`, `reply_variants_v2.py` — клиент локального нейро-TTS `ESpeech-Skynet v2_3` (`skynet-voice-v1`, `393` фразы, `_start_lock` коалесцирование без убийства стартующего демона, `_active_synths` + мягкая отсрочка `park_deferred` во время загрузки/синтеза, режимы `--defer-warmup`, `--bg-warmup` и `--start-parked` в играх с `0.0 MiB VRAM`, тихий `precache_phrase` универсальной фразы обновлений в `LocalPcmCache`, `is_ready()`, настраиваемая автовыгрузка `gpu_idle_park_sec` и парковка `0/0` VRAM), русский нормализатор версий `X.Y.Z`/числительных/дат/температур/единиц и чистый `ctypes`-сторож игр без `psutil` (`_NON_GAME_FOREGROUND_IMAGES` + `AppAtlas` `kind != "game"`) + анти-повторные реплики `ReplyVariantsV2`;
  - `stt_local_v2.py` — двухкаскадный локальный `RU+EN` STT (`auto_hybrid`: `Whisper Turbo GPU` ↔ `Parakeet CPU`, `Silero VAD` с мягким порогом `0.22`/`550 мс` для диктовки, раздельный `initial_prompt` + контекстный хвост, `hotwords <= 320`, `NeuralVadSegmenter` с двухпороговым гистерезисом `onset`/`hold` и окнами тишины `550/500/700 мс`, анти-галлюцинации субтитров + физический барьер артикуляции `<= 0.30 с`, Живая диктовка 3.2 с фонетикой безударных `-ие/-ия`: `resolve_dictation_junction_v2`, `classify_dictation_enter_mode_v2` с `hard_send_enter`, `classify_dictation_erase_mode_v2`, `normalize_dictation_control_v2`, запуск через `SkynetVSEngine.exe`);
  - `vram_governor_v2.py` — офлайн-губернатор VRAM, классификатор железа `Tier 0..3` (`classify_hardware_tier_v2`), чтение питания/батареи `SYSTEM_POWER_STATUS` (`read_system_power_status_v2`, щит настольного ПК), автопорог выгрузки ИИ на батарее `VramGovernorV2` и обнаружение нативного хоста `SkynetVSEngine.exe` (`discover_engine_host_exe`, `build_engine_launch_cmd`);
  - `cognitive_core_v2.py` — клиент локальной Системы 2 (`CognitiveCoreClientV2`, `CognitiveDaemonProcess` через `SkynetVSEngine.exe --role core`, `0` TCP-портов, `0` `python.exe`, `0` мутации ОС / броня `ActionAuthority A2`), бэкенды `cuda_8b` (`Qwen3-8B` GPU с честной парковкой `0,0 MiB VRAM`), `cpu_1_7b` (`Qwen3-1.7B` CPU `0,0 MiB VRAM` всегда в играх и на `Tier 0..1`) и сменный слот собственной нейросети `discover_own_skynet_seed_models()` (`models/own/skynet-seed-*/seed_manifest.json`), потоковая очистка Markdown + `VoiceSentenceChunker`, `R42`-настройки `chat_ui_prefs.json` и `chat_hidden_archive.json`;
  - `self_diag_v2.py` — read-only самодиагностика по 4 посуточным журналам `Flight Recorder` (`is_self_diagnosis_query_v2`, `collect_flight_recorder_context_v2`, строгий DLP-фильтр `sanitize_diag_context_v2 <= 2400` симв., детерминированный офлайн-отчёт `format_offline_self_diagnosis_ru`).
- `civil.py`, `temporal.py`, `reminder_edit.py` — русские даты/время (`parse_reminder_datetime`), длительности/таймеры (`duration`, `reminder_query`), поправки напоминаний `I06` (`Plan`, `initial`, `clock_and_topic`).
- `intents.py`, `targets.py`, `entities.json`, `classifier.py` — канонические `Intent`/`ReminderQuery`, разрешение сайтов/программ/целей (`resolve`, `program_name`), алиасы сущностей, отключаемый char-SVM `Classifier`.
- `dialogue.py`, `media_phrases.py`, `responses.py` — уточнения (`ProviderChoice`, `ReminderChoice`, `WindowChoice`), медиа-фразы и ответы (`spoken_reply`, `windows_ask_reply`, `submitted_reply`).
- `language.py`, `search.py` — заморожены (см. §1).

### 2.2. Память, обучение и данные профиля
- `knowledge.py`, `memory.py` — контракты личных фраз/уроков (`Lesson`, `Evidence`, `infer`) и хранилище `Memory` с происхождением и отзывом.
- `teaching.py`, `examples.py`, `corpus_keys.json` — очередь голосовых примеров (`Examples`, `listen`, `complete`, `review`) и SHA-256 исключения корпуса.
- `workspace.py`, `inbox.py`, `effects.py`, `clockwork.py` — напоминания, очередь `Inbox`, журнал `Workspace` и таймер `TimerWriter`.
- `transfer.py`, `chat.py` — безопасный импорт `0.8.9` (`preview_folder`, `install_folder`) и чат `Core 0.53` (`DialogDraft`, `ChatSessionState`).

### 2.3. Голос, звук и микшер WASAPI
- `sound.py` — Vosk + двухкаскадный `stt_local_v2` (мгновенный возврат в `Zero-Vosk` через `continue` без залипания в `_addressed_vosk` при разовом `None`), бесшовная `_DictationAudioSession` (`0 мс` слепой зоны, R40, таймер `1.2 с`), `ESpeech-Skynet v2_3` + потоковый `Speech.speak_stream` (нарезка предложений LLM с мгновенным прерыванием `«Стоп»`) + Edge TTS «Светлана» (`_EdgeWarmClient`, `_EdgeTtsCache` `160` фраз, DLP `sanitize_for_cloud_tts`, женский фолбэк `Светлана → Скайнет`) и офлайн-фолбэк `piper.exe` (`Speech`, `AudioRun`, `CaptureLimit`, `blocks`).
- `voice.py` — голосовые окна, двойной маршрут (Свободная диктовка 2.0 vs нормализация команд), подтверждения, цепочки и **4 посуточных операционных журнала Flight Recorder** в `runtime-<profile>/logs/` (`voice_nlu_trace_YYYY-MM-DD.log`, `perf_trace_YYYY-MM-DD.log`, `actions_windows_YYYY-MM-DD.log`, `system_health_YYYY-MM-DD.log` с автозеркалированием сбоев; `Voice`, `VoiceTraceRecorder`, `get_voice_trace`, `trace_log`, `split_ergonomic_command_chain`).
- `ducking.py` — **Anti-Ratchet WASAPI `AudioDucker 2.0`** (память базовой громкости по `app_key` в `duck_state.json`, исключение системных звуков/помощников, удержание в паузах диктовки `set_hold_predicate`, `restore_before_app_close`, `heal_own_session_volume`).
- `output.py`, `mp3_acm.py`, `winvoice.py`, `indication.py` — переключение аудиовыходов (`IPolicyConfigVista`, `Switch`), потоковый MP3 → PCM (`msacm32.dll`), SSML/Edge и `VoiceState` (`Core`, `Mic`).
- `decoder.py`, `vosk_pack.py`, `vosk_ru.json`, `pack_ui.py` — второй декодер и импорт пакетов Vosk.

### 2.4. UI 3.0 «Сцена Ядра» (`PySide6`)
- `desk.py` — классический `Desktop` (заморожен в §1), потоки аудио/микрофона/таймера, `user_prefs`, `open_modern_ui()` / `open_classic_ui()`, `AudioDucker`, прогрев Edge TTS.
- `src/skynet/ui/desktop_shell.py` — `ProductionDesktopShell`, перехват системного трея по ПКМ без раскрытия окна (`_install_modern_tray`/`build_tray_context_menu` с откатом в `deactivate_to_classic()`, `0` Б в `desk.py`), фирменный неблокирующий мини-тост `SkynetToast` (`Qt.ToolTip | WindowDoesNotAcceptFocus`), чистый `ctypes`-сэмплер `_PcHardwareSampler` (каскад GPU: `nvml.dll` → универсальный `_DxgiUniversalGpuReader` `DXGI 1.4` + `_AmdAdlGpuReader` `atiadlxx.dll` + Intel/iGPU `PDH`, `_AmdAdlCpuTempReader`, `winreg` `_shorten_cpu_brand`, Win32, Shared Memory `CoreTemp`/`MAHM`/`HWiNFO` + `PDH Thermal Zone` для `CPU °C`), `_SkynetResourceSampler`, автопрофиль `Tier 0..3`, «Инстинкт Батареи» (`_sync_power_profile`, `30 FPS` / `2500 мс` / выгрузка ИИ `15 с`) и умный предпрогрев TTS на `Tier 3` (`_maybe_prewarm_tts_smart` с `--start-parked` при старте в игре, тихим `precache_phrase` универсальной фразы обновлений в `LocalPcmCache`, `Mic.ADDRESS`, PTT, проверке обновлений и `_maybe_prewarm_tts_on_vad_onset` на начале речи), мгновенный голосовой анонс обновлений `< 0,1 с` через `_resolve_update_spoken_phrase` (`0,0 MiB VRAM` в играх и на холодном демоне), переход в мастер `0.8.9` из `DiagnosticsPage` (`_open_import_wizard_from_diagnostics`), анти-блик Сферы `260 мс` и дакинг диктовки (`R40`), голосовой вызов шпаргалки `_run_help_drawer_command` и отклик на нераспознанные адресные команды без пробуждения `espeech_daemon`, конвейер очереди команд (`start_command_queue`, барьер WinUI 3, `scenario_close_confirm`), `start_devtunnel_command`, голосовое обновление (`start_voice_update_check`).
- `src/skynet/ui/window.py`, `compact.py` — главное окно `ExpandedWindow` (чистый заголовок `f"SkynetVS {lab_release.VERSION}"`, тёмная рамка Win11 через `DwmSetWindowAttribute`, лаунчер разделов `SectionsPopover` `2×3` по кнопке `⊞` без дубля «Настроек» и `btn_settings` `⚙`, однострочный `SectionNavBar` с мини-иконками `13 px`, кликабельная `decision_pill`, потолок стартового габарита `1180×660`, уменьшение до `620×420`, плавное сжатие орбы `270→206 px` во время `ASK`/уточнений без скролла и дублей префикса, фоновые нейронные пути Мейнфрейма с 4 геодезическими мини-узлами, 4 раздельные карточки `2×2` с именным заголовком `CPU · RYZEN 7 9800X3D` / `CPU ГГц · °C` и человеческим форматом `отклик мс/с`), `_NavFlowLayout`, парящая скруглённая стеклянная шторка `StageDrawer` (`20 px`, `alpha=0` по углам, `0` клеток `PanelCard`, мягкая вуаль `_DrawerScrim` с закрытием по клику, `0 px` сдвига Сцены, выдвижение `160 мс`, закрытие по `Esc`), прозрачная 3D-сфера `CompactCompanion` (`74×74` с `alpha==0` по углам ↔ раскрытая карточка `324 px`, `alpha=250`, радиальные нейронные пути Mainframe, `2` мини-узла, скрытие `result_view` на время `ASK`, векторные иконки меню без `🎤`, `0% CPU` в фоне) и `MicLevelMeter`.
- `src/skynet/ui/pages.py` — `RemindersPage` (уплотнённая вёрстка и empty-state), `CoreChatPage` (**Диалог с Ядром 2.0**: сворачиваемая левая колонка диалогов `sidebar_panel` с живым поиском `sidebar_search` и делегатом `_ChatSidebarItemDelegate` на `QPainter` с гарантированным `hover`, 1:1 синхронная скрытая `F05`-модель `dialogs`, удаление и `Undo` для **любых** диалогов включая `Архив 0.8.9` через `runtime-*/chat_hidden_archive.json` без правки `chat-089.json`, нижняя капсула выбора мозга `btn_model_picker` с `Авто · Qwen3-8B` / `Эко · Qwen3-1.7B CPU` / динамическим слотом `Skynet-Seed` / `Доказательным ядром`, кнопки `Глубокий разбор` и `Самодиагностика`, потоковые пузыри `"Ядро Скайнет"` + бейдж модели, 4-вкладочный спойлер «Доказательство и сертификат»), `LearningPage` (4-пилюльный фильтр, `kind_combo >= 156 px`, векторные степперы `−/+` без стрелок `QSpinBox`, `0` техжаргона), `WindowsRecordingPage` (блок тумблеров + «Сохранить источники» сверху, чистая строка `[Экран · FPS · Битрейт · Обновить экраны]`, раскрываемое целевое окно снизу, `F06/R39` цел), `Import089Wizard`, `SettingsPage` (капсульные тумблеры `_ThemedCheckBox` `36×20`, единые круглые ползунки `_WheelSafeSlider` + безкнопочные капсулы `_WheelSafeSpinBox` `NoButtons` для всех `5` числовых параметров `gain`/`speed`/`seconds`/`command_window_sec`/`volume_step`, выбор `Интеллект Ядра (LLM)` `llm_mode` `F06`-чисто, векторные шевроны списков `<= 480 px`, панель `SettingsSaveBar`, скрытая по умолчанию карточка `0.8.9` в `Zero-Vosk`), `LabUpdatePanel`, `DiagnosticsPage` (сводка здоровья со спойлером сырого дампа, `4` фильтра журналов и резервный блок с кнопкой «Мастер импорта из 0.8.9…»), `TunnelsPage` («Туннели» с капсульным `TunnelStatusPill`).
- `src/skynet/ui/__init__.py`, `coordinator.py`, `service.py`, `state.py`, `theme.py`, `icons.py`, `skynetvs.ico` (7-слойная иконка `16..256 px`), `hotkey.py`, `card_events.py` — `DesktopShellCoordinator`, `HostCommandService`, `VoiceSourceAdapter`, `StageTelemetrySnapshot` (вкл. `llm_ram_mb`/`llm_vram_mb`), обновление активной записи истории на месте (`update_pending_journal_or_add`), глобальный стек шрифтов `"Segoe UI", "Segoe UI Variable Text"` (без `Agency FB`), тёмные меню без углов (`style_dark_menu`), русские контекстные меню полей ввода (`install_ru_context_menu_tree`), тёмные `QToolTip`, курсоры `PointingHandCursor`, векторные иконки `chat`/`spark`/`video`/`globe`/`activity`/`minus`/`plus`/`sections`/`sidebar`/`brain` и хоткей.
- `src/skynet/ui/orb/*` (`__init__.py`, `orb.py`, `layers.py`, `motion.py`, `volume.py`, `compact.frag`, `large.frag`) — 3D-сфера с 3 стилями (`salvation_ruby`, `synaptic_emerald`, `classic_mist`) и тумблером голосовой волны `orb_voice_wave` для GPU OpenGL и CPU `opengl32sw.dll`.
- `src/skynet/ui_lab.py` — лабораторный вход (**исключён из EXE**).

### 2.5. Адаптеры Windows 11, хост и поставки `Lab`
- `src/skynet/__init__.py`, `host.py`, `interface.py`, `main.py`, `profile.py` — `Host` (`strict_lab` vs `ergonomic`), `Console`, точка входа/probes/супервизор `SkynetVS.exe`, изоляция профиля (`tts_cache_dir`, `runtime_dir`, `relocate_legacy_tts_cache`).
- `native.py`, `applications.py`, `background.py` — `Windows` (`43` навыка), Запись 2.0 (`enumerate_display_monitors`, `RecorderV2` / `recorder_v2.exe`, `recording_prefs.json`), `spoken_app_name_ru`, `SendInput` Unicode (`send_unicode_text`, `send_virtual_key`), `last_external_foreground`, handoff лаунчеров, `is_eclipse_jvm_window`, `_wait_ergonomic_close`, `Pin`/`package_id`/`hosted_pid`, `BackgroundAction`.
- `music.py`, `recycle.py`, `recording.py`, `media_check.cpp`, `snapshots.py`, `services.py`, `assets.py`, `resources.json` — WinRT SMTC (`VK_K`, `_effective_timeline_position`), Корзина Win11 (`0x00270008`), запись/декодер дорожек, снимки PNG, погода/IP/рекордер.
- `lab_release.py`, `lab_updates.py`, `lab_runtime.py` — версия/канал `Lab`, клиент Ed25519 + дельт (`Client`, `Slots`, `reconstruct`), `ProfileInstance` / `WorkerLink`.

---

## 3. Инструментарий `ops/` (`19` Python-скриптов + `recorder_v2.cpp` + `engine_host.cpp` + `installer_host.cpp`) и проверки `verification/`

- **Навигация и операторский CLI:** `sv.py`, `ops/context.py` (`Staged Loading 2.0`: `--list`, `<domain>`, `--files`, `--heading`, `--changed`, `--strict-frozen`, `--validate`), `ops/nav.py` (AST-навигатор), `ops/cleanup_lab.py` (гигиена `D:\SkynetVS-Lab`), `ops/history.py` (сверка Git).
- **Локальные sidecar-демоны и голос/STT/LLM:** `ops/cognitive_daemon.py` (in-process sidecar `Cognitive Core v2` под `SkynetVSEngine.exe --role core`, `stdin/stdout` JSON-lines, `0` TCP-портов, `SYNCHRONIZE` watchdog, `cuda_8b` `Qwen3-8B` с FlashAttention + `/no_think` + `think_delta` + `cancel` `< 40 мс` + честной парковкой `0,0 MiB VRAM`, `cpu_1_7b` `Qwen3-1.7B` строго CPU `0,0 MiB VRAM`, сменный слот `own_seed`), `ops/espeech_daemon.py` (GPU sidecar `ESpeech-Skynet v2_3`, режимы `--defer-warmup`, `--bg-warmup` и `--start-parked`, быстрый микро-прогрев `warmup(fast=True)`, живой `set_idle_sec`, парковка в системном ОЗУ без `os._exit(0)` с защитой `engine.is_parked` от spin-loop `0% CPU` и `_trim_working_set`, `0/0` VRAM и чистый выход по `shutdown`), `ops/stt_daemon.py` (GPU/CPU sidecar `Whisper Turbo` / `Parakeet V3` + `Silero VAD`, живой `set_idle_sec`, `0` портов/окон, `SYNCHRONIZE` watchdog), `ops/build_voice_bank.py` (сборка банка `skynet-voice-v1`), `ops/register_espeech_v23.py` (регистрация манифеста `ESpeech-Skynet v2_3`).
- **Обучение, уроки и сборка:** `ops/fit.py` (замороженный тренер `0.8.9`), `ops/fit_v2.py` (детерминированный тренер `sv-nlu-v2`), `ops/review_exported_lessons.py` (офлайн-ревью экспортированных уроков `sv-approved-lessons-v1`), `ops/build_app_icon.py` (генерация 7-слойной `skynetvs.ico`), `ops/package.py` (сборка/подпись PyInstaller + `recorder_v2.exe` + `SkynetVSEngine.exe`), `ops/build_installer.py` (сборщик однофайлового установщика `SkynetVS-Setup-<ver>.exe` из верифицированного `SkynetVS.zip` через `Cabinet.dll` LZMS + `SKYNSETUP1` + `--verify-payload`), `ops/slots.py`, `ops/prepare.py`, `ops/vault.py`, `ops/media.py` (`media_check.exe`, `recorder_v2.exe`, `SkynetVSEngine.exe`, `installer_host.exe`), `ops/recorder_v2.cpp` (детерминированный C++17 DXGI Desktop Duplication + Media Foundation H.264 Level 5.2 + WASAPI AAC `96..320 kbps` рекордер с Per-Monitor DPI v2, RAM-курсором и чистым GDI-резервом), `ops/engine_host.cpp` (детерминированный C++17 `/Brepro` консольный нативный хост `SkynetVSEngine.exe` с иконкой, `VS_VERSION_INFO` и in-process загрузкой `python3XX.dll` + `__PYVENV_LAUNCHER__` без дочерних `python.exe`), `ops/installer_host.cpp` (детерминированный C++17 `/Brepro` автономный Win32 x64 GUI-установщик/деинсталлятор `asInvoker` с `PerMonitorV2`, 7-слойной иконкой, `bcrypt.dll` SHA-256, `Cabinet.dll` LZMS, защитой от симлинков, мьютексом `Local\SkynetVS.Desktop06.lab`, `update_endpoint.json`, сверкой `active.json`, ярлыками и реестром `HKCU`).
- **Аудит и самовалидация:** `verification/audit.py` — ведомость `sv.py evidence` (`inventory()`, `lab_recheck()`, `task_register()`, `project_context()` → `ops/context.py:validate_project_context()`, `package()`).
- **Регрессионные проверки:** `verification/desktop0939_checks.py`..`desktop091a_checks.py`, `verification/context_v2_checks.py`, `modern_release_checks.py`, `r36_unit_checks.py`, `desktop32_checks.py`, `desktop321_checks.py`, `desktop31_review.py` — регрессии `0.9.0–0.9.39` и самовалидатор контекста.
- **Контракты и испытания:** `verification/contracts.py` + `runtime.py` (`sv.py test`, `161 980` кейсов), `turns.py`, `close_guard.py`, `recycle_trials.py`, `snapshot_trials.py`, `music_trials.py`, `interruptions.py`, `voice_cycle.py`, `passage.py`, `replay.py`, `continuity.py`, `recovery.py`.
- `verification/simulator.py` — симулятор A (**запрещён к импорту из продукта**, контроль `sv.py contents`).

---

## 4. Ключевые точки входа крупных файлов

Для точных актуальных диапазонов строк `[L<start>-L<end>]` перед чтением запускайте `ops/context.py <domain>` или `ops/context.py --heading <имя>`:

- **`host.py`:** `Host` (`set_policy`, `submit`, `confirm`, `decline`, `ask`, `answer_slot`, `capture_edit`, `apply_edit`, `cancel`, `collect_background`, `collect_recording`, `mark_read`, `review_queue`, `health`, `blocked`).
- **`desk.py`:** `Desktop` (`submit`, `handle`, `confirm`, `decision`, `speak_reply`, `should_speak_result`, `say`, `listen`, `toggle_standby`, `trigger_push_to_talk`, `pause_standby_address`, `pause_audio_for_lock`, `resume_audio`, `sync_edge_prewarm`, `maybe_recover_audio_ducking`, `maybe_heal_own_audio_session`, `open_modern_ui`, `open_classic_ui`, `save_user_prefs`, `save`, `poll`, `closeEvent`).
- **`ui/desktop_shell.py`:** `ProductionDesktopShell` (`submit_command`, `start_command_queue`, `cancel_command_queue`, `start_devtunnel_command`, `approve_decision`, `reject_decision`, `answer_clarification`, `handle_voice_result`, `apply_dictation`, `cancel_dictation`, `start_voice_update_check`, `start_recording_direct`, `stop_recording_modern`, `export_recording_inline`, `poll_voice`, `activate`, `shutdown`).
- **`voice.py`:** `VoiceTraceRecorder` / `get_voice_trace` / `trace_log`; `Voice` (`open`, `arm`, `endpoint`, `receive`, `speaking`, `finished`, `enter_text`, `take_correction`, `inspect_review`, `accept_field`, `accept_local`); `split_ergonomic_command_chain`, `normalize_voice_decision`, `normalize_voice_update_command`, `normalize_time_date_command`, `format_local_time_date`.
- **`sound.py`:** `Speech` (`load`, `set_local_stt_mode`, `transcribe`, `readings`, `utterance`, `addressed`, `wait_address`, `hear`, `speak`, `render`, `online`, `play`, `start_edge_prewarm`, `warm_edge_socket`, `warm_edge_session`); `_EdgeTtsCache`, `_EdgeWarmClient`, `AudioRun`, `CaptureLimit`, `blocks`, `sanitize_for_cloud_tts`.

---

## 5. Шпаргалка: правка или добавление модуля

1. Запустить `ops/context.py --files <paths>` (или `--changed --strict-frozen`) и убедиться, что файл не входит в `14` замороженных путей (§1).
2. При добавлении нового модуля в `src/skynet/`, `ops/` или нового чека `verification/desktop09XX_checks.py` прописать его в [manifest.json](manifest.json) (явно, без групповых масок `verification/*`) и описать в этой Карте Проекта, затем проверить `ops/context.py --validate` (`rc=0`).
3. При правке/добавлении в `src/skynet/` обновить пины в `verification/audit.py`:
   - `src/skynet/ui/*` или `src/skynet/reminder_edit.py` → словарь `DESKTOP31` (строки 23–46);
   - `src/skynet/nlu/*` → словарь `NLU_V2` (строки 47–64);
   - иной файл `src/skynet/*.py` → второе значение `(build49_sha, new_sha)` в `package() -> changes` (строки 127–191); новый модуль верхнего уровня → `(None, new_sha)`.
4. При добавлении подпакета или динамического импорта обновить `ops/package.py:assemble()`: `--collect-submodules skynet.<pkg>` / `--hidden-import skynet.<mod>` / `--add-data`. После сборки проверить `sv.py contents` (модуль в `PYZ.pyz`, без `ui_lab` и `verification`).
5. Пересчитать `docs/desktop/evidence/sha256.json` (`inventory()`: `sv.py`, `docs/project/README.md`, `docs/project/backlog.md`, `src/`, `ops/`, `verification/`, `docs/desktop/`) и проверить `sv.py evidence` (`rc=0`, автоматически вызывает `ops/context.py:validate_project_context()`).
