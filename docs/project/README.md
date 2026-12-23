# Передача работы · SkynetVS (`codex/architecture-v2`)

**Актуальный статус:** ветка `codex/architecture-v2`, активный опубликованный релиз в канале `Lab` — **`Desktop 0.9.22 Lab` (`build78-lab-0922-a1`, `catalog-0.9.22-20f4c71af6c7`, checkpoint `74d505a8`)**; резерв отката — **`Desktop 0.9.21 Lab` (`catalog-0.9.21-57f452f7ac9c`)**.
**Правило скользящего окна (`<= 16 КБ`):** в этом файле подробно хранятся ровно **2 оперативных релиза** (активный опубликованный и резервный слот отката); более ранние сводки переносятся дословно без потери фактов в `docs/project/history/`.
**Инфраструктура `Staged Loading 2.0`:** [Карта Проекта](project-map.md), роутер [manifest.json](manifest.json) + [ops/context.py](../../ops/context.py) (`--heading`, `--changed`, `--validate` в `sv.py evidence`), [Дорожная карта](roadmap.md) и `Gate Routing Matrix` в [AGENTS.md](../../AGENTS.md).

**Навигация и точка входа:**
- [AGENTS.md](../../AGENTS.md) · [Карта Проекта](project-map.md) · [Карта документации](documentation.md) · [Дорожная карта](roadmap.md) · [Единый реестр задач](backlog.md)
- [Паритет 51 класса](../desktop/parity.md) · [Стенд и команды](../desktop/run.md) · [Модели](../desktop/models.md) · [Критический аудит B](../desktop/README.md) · [Повтор 15 потоков](../desktop/evidence/lab-recheck.json)
- **Архив прошлых релизов (дословно, без потери фактов):** [Desktop 0.9.17 – 0.9.20 Lab](history/releases-0917-0920.md) · [Desktop 0.9.0 – 0.9.16 Lab](history/releases-090-0913.md) · [Desktop B до 0.9.0 (build49 / RC 3.2 / R01–R38 / I14)](history/releases-desktop-b-pre090.md)

---

## 1. Скользящее окно: 2 оперативных релиза (`Lab`)

### Desktop 0.9.22 Lab (`build78-lab-0922-a1` · активный опубликованный релиз · Этап 3, Шаг 3.3 `R27` / `I12`)
- **Поставка:** база `cd18e73a` → принятый checkpoint `74d505a8` (дерево `db6c04f2`, `package_receipt_tree` `9f228097`), `VERSION = "0.9.22"`, `0` Б diff в `14` замороженных путях, `51` `src/skynet/*.py`, `16` ф. `src/skynet/nlu/` (`+stt_local_v2.py`, `669` в `PYZ.pyz`), `43 / 53` навыков, `0` `CRLF`, `0` модалок, `strict_lab`/`A2`/`R42`/`F06` 100%.
- **Реализовано (+ 4 правки ревью A.1):** (1) **Модели и рантайм (`R27`/`I12`):** `models/vendor/whisper-large-v3-turbo-ct2` (`c251caf290a8e447`, `MIT`, + `silero_vad.onnx`) и `parakeet-tdt-0.6b-v3-int8` (`bedc95271af757d7`, `CC-BY-4.0`) в `models/registry/` (`sv.py models` `7` манифестов PASS), `D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\` + sidecar `ops/stt_daemon.py` (`0` портов/окон, `SYNCHRONIZE` watchdog, `vad_parameters` `speech_pad_ms=400`/`threshold=0.38`, парковка `0,0 MiB VRAM` выходом процесса через `45 с` или `park`); (2) **Двухкаскадный STT и двойной маршрут (`stt_local_v2.py`, `sound.py`, `voice.py`):** `auto_hybrid` (`Whisper GPU` ↔ `Parakeet CPU 0,0 MiB VRAM`), `hotwords <= 320`, PCM16-буфер при `choices=False`, `300 мс` pre-roll + live-переключение `vosk_only→auto_hybrid`, отсечка шума `Silero VAD` в `addressed` через `Endpoint("")`, `anchor_wake_prefix_v2(..., vosk_verified_wake=True)`, `_ERGONOMIC_ADDRESS_RE` (`і`/`…`/`–`), Свободная диктовка 2.0 (пунктуация/регистр/латиница, `<= 256`) vs `normalize_stt_command_text_v2` (+ `QUESTIONS`), очистка пунктуации в `finish_sample` и `host.personal(punct_free)`; (3) **`NLU v2` и `SettingsPage`:** распределённый глагол на `2–4` ПО в `chains_v2.py`, фонетический `DevTunnel` + `адрес(а) а?портов` в `morphology.py`, глагольное лечение `Parakeet V3` в `asr_heal.py` (`19/26 → 23/26`), выбор `stt_engine` (`runtime-*/voice_prefs.json`, `F06`, `0` клиппинга `7` вкладок `920/680 px`).
- **Артефакты и публикация (`http://127.0.0.1:38742/v1/lab/`, `catalog-0.9.22-20f4c71af6c7`):** стенд `D:\SkynetVS-Lab\Desktop0922-Lab-20261223`, слот `slot-531b6f51086c` (`previous slot-3b5f12ea6899`), `--pin b439c1913cf3ebbfadd6ef914ba75493bf94202e300d0f86dc8cc465597a09b4`; `SkynetVS.zip` `251 478 268` Б (`693` ф., SHA-256 `20f4c71af6c7cf8922c871a3e0f6ff43622b6fa8684f918d0f4b6c62f18c5a5c`), `SkynetVS.exe` `6 318 275` Б (SHA-256 `a19b163396f001c158e1c5e1eddfb07fadb275ec2696cdc347853632b766d2c1`), `release.json` SHA-256 `f33ca4827040a73c9df40406bc32179cb5a68df4c8e956a41ea59cc98e6aa23a`, дельта `0.9.21 → 0.9.22`: `6 651 609` Б (`6,34 МиБ`, SHA-256 `0e4de944882cb24510ed9cec975405484ae1ee55b507a8c86ed1f8fe36d58ed5`, переиспользовано `244 838 664` Б), контейнер `skynetvs-updates-1` `healthy` `4157f5d4...`, откат `catalog-0.9.21-57f452f7ac9c` сохранён, квитанция `D:\SkynetVS-Lab\publish-lab-0922-20f4c71af6c7\published.json`. Stage A+A.1 (`desktop0922_checks` `26/26` Oracle/Whisper, `23/26` Parakeet, `0/5` галлюцинаций, `111,3 мс`, `desktop0921..099`, `modern_release`, `r36_unit`, `turns`, `desktop096 --exe` `2484/1312 мс`, `sv.py models 7`/`migration`/`interruptions`/`close-guard 24/24`/`playback`/`test 161 980 p95=8,11 мс`/`build..evidence`) и **Stage B LIVE Win11** (`40,19 с`: EXE `1766 мс` `hwnd_has_icon=true` `rc=0`, `7` вкладок `920/640` и `680/560` `0` клиппинга + `F06` `stt_engine`, живой `ESpeech-Skynet v2_3` `VRAM 0/0`, живые `Whisper GPU` `A03`/`A07`/`A05`/`D03 VAD→""` + WDDM/`nvidia-smi` `1901,53→0,0 MiB`, `Parakeet CPU` `A01` `0,0 MiB`, живой `SendInput` в `notepad.exe` `Привет/main/4290/HTTPS` + `PRESS_ENTER` + выход, `0` сирот, буфер `643→643` и громкость `1,0` целы) `PASS`. [Доказательства 0.9.22 Lab](../desktop/evidence/desktop-0922-lab.json).

### Desktop 0.9.21 Lab (`build77-lab-0921` · сохранённый резерв отката)
- **Поставка:** база `0103f7f5` → принятый checkpoint `36ec71dd` (дерево `99178af0`, `package_receipt_tree` `36a4b3e0`), `VERSION = "0.9.21"`, `0` Б diff в `14` замороженных путях, `51` `src/skynet/*.py`, `43 / 53` навыков, `0` `CRLF`, `0` модалок, `strict_lab`/`A2`/`R42`/`R40` 100%.
- **Реализовано (+ 3 правки ревью A.1):** защита повторного `OPEN_APP("dyn:eclipse")` от второй JVM (`reused_existing=True`, `0` `Popen`), умное ожидание выхода IDE `_wait_ergonomic_close` (`6/25 с`, `pre_close_hwnds`, Win64 `PTR`), идемпотентные шаги очередей, единое сводное подтверждение `scenario_close_confirm` (`R40`), убывающая сортировка `SkynetVS_Tunnel_Manager*`, фикс `MUSIC_RESTART` на Electron SMTC и посуточная ротация логов `Flight Recorder` (`5/7/30` дн. в `DiagnosticsPage`).
- **Артефакты (`catalog-0.9.21-57f452f7ac9c`):** стенд `D:\SkynetVS-Lab\Desktop0921-Lab-20261223`, слот `slot-ecb1e8da8d46` (`previous slot-513fea65679f`), `SkynetVS.zip` `251 448 628` Б (`57f452f7ac9c4d0e00a0b79bf68540c6fcba080711ab95852e1357f6ae2826d5`), `SkynetVS.exe` `6 288 688` Б (`d74369b93884...`), `release.json` `50353b7bccfe...`, дельта `0.9.20 → 0.9.21`: `6 621 969` Б (`6c03b935...`), квитанция `D:\SkynetVS-Lab\publish-lab-0921-57f452f7ac9c\published.json`. Stage A+A.1+B LIVE Win11 (`29,66 с`) `PASS`. [Доказательства 0.9.21 Lab](../desktop/evidence/desktop-0921-lab.json).

> Более ранние релизы `Desktop 0.9.17 – 0.9.20 Lab` перенесены дословно в [docs/project/history/releases-0917-0920.md](history/releases-0917-0920.md); `0.9.0 – 0.9.16 Lab` — в [releases-090-0913.md](history/releases-090-0913.md).

---

## 2. Быстрый старт и стенды

1. Прочитайте [AGENTS.md](../../AGENTS.md) целиком и запросите доменный контекст (`Staged Loading 2.0`, `< 100–150 мс`):
~~~powershell
git status --short --branch; git rev-parse HEAD
.\.venv\Scripts\python.exe -I -S -B ops/context.py <domain>
.\.venv\Scripts\python.exe -I -S -B ops/context.py --changed --strict-frozen
.\.venv\Scripts\python.exe -I -S -B ops/context.py --validate
.\.venv\Scripts\python.exe -I -B -X utf8 sv.py evidence
~~~
2. **Стенды `D:\SkynetVS-Lab` (сохранять активные/резервные слоты):** `B16-afe96736` (`active slot-313507a12468`, `previous slot-cb651611a285`), `Desktop0922-Lab-20261223` (опубликованный `build78-lab-0922-a1`, `slot-531b6f51086c`, `previous slot-3b5f12ea6899`), `Desktop0921-Lab-20261223` (резерв отката `build77-lab-0921`, `slot-ecb1e8da8d46`), `Desktop0920-Lab-20261223` (`build76-lab-0920`, `slot-150b57f9ec87`), `Desktop0919-Lab-20261223` (`build75-lab-0919`, `slot-eabb0a1a45c2`), `desktop-b-runtime\voice-engine-v23` и `stt-engine-v1`. Модели в `C:\Project\SkynetVS\models` по [models.md](../desktop/models.md); архивные `joblib`, `.env`, профиль владельца и `main` вне правок.
3. **Границы:** `WAITING`/`SUBMITTED` не успех, `UNKNOWN` запрещает повтор, `R42` запрещает подкаталоги в `foundation-*`; живые тесты Win11 — только по предварительному разрешению Сергея в изолированном профиле на `D:\SkynetVS-Lab`.

---

## 3. Следующий шаг · Шаг 3.4 (установщик и HTTPS-обновления)

Релиз **`Desktop 0.9.22 Lab` (`build78-lab-0922-a1`, `catalog-0.9.22-20f4c71af6c7`)** опубликован на локальном сервере обновлений (`http://127.0.0.1:38742/v1/lab/`, дельта `0.9.21 → 0.9.22`: `6 651 609` Б / `6,34 МиБ`, резерв отката `catalog-0.9.21-57f452f7ac9c` сохранён). Следующий продуктовый этап: **Этап 3, Шаг 3.4** — однофайловый установщик `SkynetVS-Setup.exe` и HTTPS-доставка обновлений через `devtunnel` ([Дорожная карта](roadmap.md)).
