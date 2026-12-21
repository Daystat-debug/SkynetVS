# Карта Проекта SkynetVS (`codex/architecture-v2`)

Инженерная карта слоёв `src/skynet/`, `ops/` и `verification/`. Для быстрого подбора контекста перед задачей используйте:

~~~powershell
.\.venv\Scripts\python.exe -I -S -B ops/context.py --list
.\.venv\Scripts\python.exe -I -S -B ops/context.py <domain>
.\.venv\Scripts\python.exe -I -S -B ops/context.py --files <path1> [path2 ...]
~~~

Базовые инварианты:
- Единый координатор — `Host` (`src/skynet/host.py`) поверх `ActionBroker` / `ActionAuthority` (`A2`). Голос и UI дают только предложение; успех озвучивается после квитанции; отказы терминальны; `UNKNOWN` запрещает повтор.
- Две политики `Host`: `strict_lab` (эталон `build49` / `0.8.9`, 100% регрессия) и `ergonomic` (Modern UI 3.0 + `NLU v2`, Уровни 0/1 авто, Уровень 2 строго через `ASK`).
- `43` навыка `Windows.skills` / `53` всего (`51` класс в [parity.md](../desktop/parity.md)); `R42` запрещает подкаталоги и `.log` внутри `foundation-*` (кэш TTS — `tts-cache-<profile>`, runtime-логи — `runtime-<profile>`).

---

## 1. Замороженное ядро и неприкасаемые модули (`0` байт diff)

Не менять без отдельного архитектурного решения и пересмотра пинов `verification/audit.py`:

| Путь | Основание заморозки | Что сломается |
|---|---|---|
| `src/skynet/kernel/*` (`action_authority.py`, `action_broker.py`, `action_contract.py`, `coordinator.py`, `journal.py`, `language.py`, `timer.py`) | Ядро `A2`, границы действий и журнал квитанций | `audit.py:package()`, `sv.py test`, `sv.py replay` |
| `src/skynet/win32.py` | Жёсткий пин `R38` (`R38_REVIEW_ADAPTER`, `final_check`, `close_guard`) | `audit.py:package()` и `audit.py:close_guard()` |
| `src/skynet/search.py` | Жёсткий пин `frames_transfer()` | `audit.py:frames_transfer()` |
| `src/skynet/language.py` | Исторический пин `frames_transfer()` + `161 980` кейсов `sv.py test` | `audit.py:frames_transfer()`, `sv.py test`. Новая NLU-логика `ergonomic` пишется в `src/skynet/nlu/` |

---

## 2. Слои кода `src/skynet/`

### 2.1. Интеллект и язык
- `src/skynet/nlu/` — **офлайн-контур `NLU v2`** (`policy == "ergonomic"`, `0` внешних/LLM зависимостей):
  - `__init__.py` — публичный экспорт;
  - `asr_heal.py` — лексический анти-шум малого Vosk (`heal_vosk_command_text`) и автолечение `Readings.alternatives` (`resolve_vosk_readings_v2`, `SequenceMatcher >= 0.78`, Level-2 `ASK` guard);
  - `morphology.py` — морфология, вводные/модальные обёртки, инверсии `OV -> VO`, относительная громкость (`needs_current_volume`), доли времени/половины часа, щит отрицаний (`CanonicalCommand`, `canonicalize_ergonomic_command`);
  - `chains_v2.py` — Умная очередь 2.0 и `Partial Chain Honesty` (`split_ergonomic_chain_v2`, `ChainSegmentResult`, `ChainParseResult`).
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
- `sound.py` — Vosk STT, Edge TTS (`_EdgeWarmClient`, `_EdgeTtsCache` 160 фраз, DLP `sanitize_for_cloud_tts`) и офлайн-фолбэк `piper.exe` (`Speech`, `AudioRun`, `CaptureLimit`, `blocks`).
- `voice.py` — голосовые окна, подтверждения, цепочки и **Flight Recorder** (`Voice`, `VoiceTraceRecorder`, `get_voice_trace`, `trace_log`, `split_ergonomic_command_chain`).
- `ducking.py` — **Anti-Ratchet WASAPI `AudioDucker 2.0`** (память базовой громкости по `app_key` в `duck_state.json`, исключение системных звуков/помощников, `restore_before_app_close`, `heal_own_session_volume`).
- `output.py`, `mp3_acm.py`, `winvoice.py`, `indication.py` — переключение аудиовыходов (`IPolicyConfigVista`, `Switch`), потоковый MP3 → PCM (`msacm32.dll`), SSML/Edge и `VoiceState` (`Core`, `Mic`).
- `decoder.py`, `vosk_pack.py`, `vosk_ru.json`, `pack_ui.py` — второй декодер и импорт пакетов Vosk.

### 2.4. UI 3.0 «Сцена Ядра» (`PySide6`)
- `desk.py` — классический `Desktop`, потоки аудио/микрофона/таймера, `user_prefs`, `open_modern_ui()` / `open_classic_ui()`, `AudioDucker`, прогрев Edge TTS.
- `src/skynet/ui/desktop_shell.py` — `ProductionDesktopShell`, конвейер очереди команд (`start_command_queue`, барьер WinUI 3), голосовое обновление (`start_voice_update_check`).
- `src/skynet/ui/window.py`, `compact.py` — главное окно `ExpandedWindow`, панель `StageDrawer`, прозрачная 3D-сфера `CompactCompanion` (`74×74`) и `MicLevelMeter`.
- `src/skynet/ui/pages.py` — `RemindersPage`, `CoreChatPage`, `LearningPage`, `WindowsRecordingPage`, `Import089Wizard`, `SettingsPage`, `LabUpdatePanel`, `DiagnosticsPage` (карточка Flight Recorder `trace_view`).
- `src/skynet/ui/coordinator.py`, `service.py`, `state.py`, `theme.py`, `icons.py`, `hotkey.py`, `card_events.py` — `DesktopShellCoordinator`, `HostCommandService`, `VoiceSourceAdapter`, состояние, тема, иконки и хоткей.
- `src/skynet/ui/orb/*` (`orb.py`, `layers.py`, `motion.py`, `volume.py`, `compact.frag`, `large.frag`) — 3D-сфера (OpenGL + CPU `opengl32sw.dll`).
- `src/skynet/ui_lab.py` — лабораторный вход (**исключён из EXE**).

### 2.5. Адаптеры Windows 11, хост и поставки `Lab`
- `host.py`, `interface.py`, `main.py`, `profile.py` — `Host` (`strict_lab` vs `ergonomic`), `Console`, точка входа/probes/супервизор `SkynetVS.exe`, изоляция профиля (`tts_cache_dir`, `runtime_dir`, `relocate_legacy_tts_cache`).
- `native.py`, `applications.py`, `background.py` — `Windows` (`43` навыка), `spoken_app_name_ru`, `SendInput` Unicode (`send_unicode_text`, `send_virtual_key`), `last_external_foreground`, `Pin`/`package_id`/`hosted_pid`, `BackgroundAction`.
- `music.py`, `recycle.py`, `recording.py`, `media_check.cpp`, `snapshots.py`, `services.py`, `assets.py`, `resources.json` — WinRT SMTC (`VK_K`), Корзина Win11 (`0x00270008`), запись/декодер дорожек, снимки PNG, погода/IP/рекордер.
- `lab_release.py`, `lab_updates.py`, `lab_runtime.py` — версия/канал `Lab`, клиент Ed25519 + дельт (`Client`, `Slots`, `reconstruct`), `ProfileInstance` / `WorkerLink`.

---

## 3. Инструментарий `ops/` и проверки `verification/`

- `sv.py`, `ops/context.py`, `ops/cleanup_lab.py`, `ops/nav.py`, `ops/package.py`, `ops/slots.py`, `ops/prepare.py`, `ops/vault.py`, `ops/fit.py`, `ops/media.py`, `ops/history.py` — операторский CLI, роутер доменов, штатная гигиена `D:\SkynetVS-Lab` (`--dry-run`/`--apply`), AST-навигатор, сборка/подпись PyInstaller, слоты, ассеты, хранилище моделей, обучение, `media_check.exe`, сверка Git.
- `verification/audit.py` — ведомость `sv.py evidence` (`inventory()`, `lab_recheck()`, `task_register()`, `package()`).
- `verification/desktop0916_checks.py`..`desktop091a_checks.py`, `modern_release_checks.py`, `r36_unit_checks.py`, `desktop32_checks.py`, `desktop321_checks.py`, `desktop31_review.py` — регрессии `0.9.0–0.9.16`.
- `verification/contracts.py` + `runtime.py` (`sv.py test`, `161 980` кейсов), `turns.py`, `close_guard.py`, `recycle_trials.py`, `snapshot_trials.py`, `music_trials.py`, `interruptions.py`, `voice_cycle.py`, `passage.py`, `replay.py`, `continuity.py`, `recovery.py`.
- `verification/simulator.py` — симулятор A (**запрещён к импорту из продукта**, контроль `sv.py contents`).

---

## 4. Ключевые точки входа крупных файлов

- **`host.py`:** `Host` (`set_policy`, `submit`, `confirm`, `decline`, `ask`, `answer_slot`, `capture_edit`, `apply_edit`, `cancel`, `collect_background`, `collect_recording`, `mark_read`, `review_queue`, `health`, `blocked`).
- **`desk.py`:** `Desktop` (`submit`, `handle`, `confirm`, `decision`, `speak_reply`, `should_speak_result`, `say`, `listen`, `toggle_standby`, `trigger_push_to_talk`, `pause_standby_address`, `pause_audio_for_lock`, `resume_audio`, `sync_edge_prewarm`, `maybe_recover_audio_ducking`, `maybe_heal_own_audio_session`, `open_modern_ui`, `open_classic_ui`, `save_user_prefs`, `save`, `poll`, `closeEvent`).
- **`ui/desktop_shell.py`:** `ProductionDesktopShell` (`submit_command`, `start_command_queue`, `cancel_command_queue`, `approve_decision`, `reject_decision`, `answer_clarification`, `handle_voice_result`, `apply_dictation`, `cancel_dictation`, `start_voice_update_check`, `start_recording_direct`, `stop_recording_modern`, `export_recording_inline`, `poll_voice`, `activate`, `shutdown`).
- **`voice.py`:** `VoiceTraceRecorder` / `get_voice_trace` / `trace_log`; `Voice` (`open`, `arm`, `endpoint`, `receive`, `speaking`, `finished`, `enter_text`, `take_correction`, `inspect_review`, `accept_field`, `accept_local`); `split_ergonomic_command_chain`, `normalize_voice_decision`, `normalize_voice_update_command`, `normalize_time_date_command`, `format_local_time_date`.
- **`sound.py`:** `Speech` (`load`, `transcribe`, `readings`, `utterance`, `addressed`, `wait_address`, `hear`, `speak`, `render`, `online`, `play`, `start_edge_prewarm`, `warm_edge_socket`, `warm_edge_session`); `_EdgeTtsCache`, `_EdgeWarmClient`, `AudioRun`, `CaptureLimit`, `blocks`, `sanitize_for_cloud_tts`.

---

## 5. Шпаргалка: правка или добавление модуля

1. Запустить `ops/context.py --files <paths>` и убедиться, что файл не заморожен (§1).
2. При правке/добавлении в `src/skynet/` обновить пины в `verification/audit.py`:
   - `src/skynet/ui/*` или `src/skynet/reminder_edit.py` → словарь `DESKTOP31` (строки 23–45);
   - `src/skynet/nlu/*` → словарь `NLU_V2` (строки 46–51);
   - иной файл `src/skynet/*.py` → второе значение `(build49_sha, new_sha)` в `package() -> changes` (строки 116–178); новый модуль верхнего уровня → `(None, new_sha)`.
3. При добавлении подпакета или динамического импорта обновить `ops/package.py:assemble()` (строки 90–110): `--collect-submodules skynet.<pkg>` / `--hidden-import skynet.<mod>` / `--add-data`. После сборки проверить `sv.py contents` (модуль в `PYZ.pyz`, без `ui_lab` и `verification`).
4. Пересчитать `docs/desktop/evidence/sha256.json` (`inventory()`: `sv.py`, `docs/project/README.md`, `docs/project/backlog.md`, `src/`, `ops/`, `verification/`, `docs/desktop/`) и проверить `sv.py evidence` (`rc=0`).
