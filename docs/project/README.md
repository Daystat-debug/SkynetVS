# Передача работы · SkynetVS (`codex/architecture-v2`)

**Актуальный статус:** ветка `codex/architecture-v2` (локальная, без `git push`), опубликованный релиз в канале `Lab` — **`Desktop 0.9.17 Lab` (`build73-lab-0917`, Этап 2, Шаг 2.2)**, принят Архитектором (`PASS`) и подтверждён владельцем. Инфраструктура навигации: [Карта Проекта](project-map.md), роутер [manifest.json](manifest.json) + [ops/context.py](../../ops/context.py), архив [docs/project/history/](history/releases-090-0913.md), [Дорожная карта](roadmap.md) и `Gate Routing Matrix` в [AGENTS.md](../../AGENTS.md).

**Навигация и точка входа:**
- [AGENTS.md](../../AGENTS.md) · [Карта Проекта](project-map.md) · [Карта документации](documentation.md) · [Дорожная карта](roadmap.md) · [Единый реестр задач](backlog.md)
- [Паритет 51 класса](../desktop/parity.md) · [Стенд и команды](../desktop/run.md) · [Модели](../desktop/models.md) · [Критический аудит B](../desktop/README.md) · [Повтор 15 потоков](../desktop/evidence/lab-recheck.json)
- **Архив прошлых релизов (дословно, без потери фактов):** [Desktop 0.9.0 – 0.9.14 Lab](history/releases-090-0913.md) · [Desktop B до 0.9.0 (build49 / RC 3.2 / R01–R38 / I14)](history/releases-desktop-b-pre090.md)

---

## 1. Последние 3 опубликованных релиза (`Lab`)

### Desktop 0.9.17 Lab (`build73-lab-0917` · Этап 2, Шаг 2.2 · активный релиз)
- **Git и поставка:** база `3c9b24a1` → принятый checkpoint `3310dfa8` (дерево `cbb5deb5`, `package_receipt_tree` `fad9e829`), `VERSION = "0.9.17"`, `0` байт diff во всех `11` замороженных файлах (`kernel/*`, `win32.py`, `search.py`, `language.py`, `targets.py`, `entities.json`, `resources.json`, `corpus_keys.json`, `verification/intents.json`, `verification/nlu_recipe.json`, `ops/fit.py`), `6` подмодулей `skynet.nlu.*` и оба JSON (`app_atlas_data.json`, `weights_v2.json`) сверены в `PYZ.pyz`/`_internal/skynet/nlu/`, `strict_lab` и `R42` сохранены 100%.
- **Что реализовано (`policy == "ergonomic"`, 100% офлайн):**
  1. **Закрытие 3 живых находок `0.9.16`:** (`R26`) дедлайн доигрывания фразы обновления `1,5 → 5,0 с` + ожидание `speak`/`prepare` в `desktop_shell.py`, фраза поднята на позицию `9` в `EDGE_PREWARM_PHRASES` (`sound.py`); (`I01`/`R24`) универсальное снятие начальных союзов (`а`/`ну`/`и`/`так`) и нейтральных `сейчас`/`прямо сейчас`/`быстренько` вне payload с сохранением щита отрицаний; расширенный `Partial Chain Honesty` в `chains_v2.py` без «затем» (`«который час зачем улетают утки и какое число»` → честные `2 из 3`).
  2. **Атлас ПО + фоновый сканер (`src/skynet/nlu/app_atlas.py`, `app_atlas_data.json`):** `395` записей (`122` игры + `273` программы, `1 639` алиасов, `0` латиницы в `spoken_ru`), stdlib `PCAppIndex` (`0` дочерних процессов, `87–91 мс` скан, `0,0024 мс` поиск, `209` ПО на ПК вкл. Riot/LoL и Steam), маршрут `dyn:<key>` (`OPEN_APP` Ур.1 с handoff `6,0 с`, `CLOSE_APP` строго `ASK` Ур.2) и честный ответ `app_not_installed` с 100% кириллической озвучкой.
  3. **Классификатор + Slot Binding Gate `sv-nlu-v2` (`ops/fit_v2.py`, `verification/nlu_v2_corpus.json`, `src/skynet/nlu/model_v2.py`, `weights_v2.json`):** `2 554` примеров (`39` классов, `366` `OUT_OF_DOMAIN`), `LinearSVC + Sigmoid CV3` (`cv3_accuracy = 0,90094`, `cv3_macro_f1 = 0,91417`, `export_max_abs_error = 1.311e-6`, детерминированный SHA-256 `d19babd3962fb690cae7b0702d479057b690cbb08f157fb3cf5cbef2593667ee`, `sv.py models` PASS, `p95 = 0,564 мс`, тег `[NLU v2 · МОДЕЛЬ]`).
- **Артефакты и публикация (`http://127.0.0.1:38742/v1/lab/`, `catalog-0.9.17-a0b6ca747a5e`):**
  - Стенд `D:\SkynetVS-Lab\Desktop0917-Lab-20261222`, слот `slot-94fe72185917`, `--pin fa338cf021978b8b64a9e81d96b255647fb9ac81d70f721d1199a363c416cf86`.
  - `SkynetVS.zip`: `193 474 751` Б (`689` файлов), SHA-256 `a0b6ca747a5e1e3bcaa8d489845722d08adeaa9ae2ee5fd6f14762732c5574e9`; `SkynetVS.exe`: `5 977 746` Б, SHA-256 `b492786ca9c1a95f50b3a36014205968a0efc92b89d19735ea69ef1e6d9856e6`; `release.json` SHA-256 `81d6689b0b76ca0a14ba592201b4f9b779c892c2377caa102d19cb0dc76a7170`; дельта `0.9.16 → 0.9.17`: `8 515 248` Б (`8,12 МиБ`), SHA-256 `e70212a81acac465177f7d133cd4b997939cad72e50648bdb3a26dd1045482c7`; контейнер `skynetvs-updates-1` `healthy` `5ecf97f3...`; откат `catalog-0.9.16-425dbe5260c4` сохранён; квитанция `D:\SkynetVS-Lab\publish-lab-0917-a0b6ca747a5e\published.json`.
- **Проверки:** Этап А — `desktop0917_checks.py` (`4/4`, `31/31` held-out, `0/366` OOD, `0/105` `RECORDING_MENTION`), `desktop0916`..`099`, `modern_release_checks`, `r36_unit_checks`, `turns`, `sv.py models`/`targets`/`close-guard`/`recycle`/`snapshots`/`playback`/`interruptions`/`test` (`161 980`, `p95=4,83 мс`), `passage` (`306×2×2`), `sv.py evidence`, `verify`/`restore`/`contents`/`probe`/`cycle`/`desktop096_checks --exe`. Этап Б (авторизованный Win11, `39,66 с`): `PCAppIndex 90,96 мс` (`209` ПО, LoL без запуска), `«а открой сейчас блокнот»`, `«открой блендер»`, `«…зачем улетают утки…»` `2 из 3`, `«что там по времени»` `[NLU v2 · МОДЕЛЬ]`, EXE `817 мс` (`rc=0`, `R42` чисто). [Доказательства 0.9.17 Lab](../desktop/evidence/desktop-0917-lab.json) · [Паспорт sv-nlu-v2](../desktop/evidence/nlu-v2-training.json).

### Desktop 0.9.16 Lab (`build72-lab-0916` · Этап 2, Шаг 2.1 · резервный релиз)
- **Git и поставка:** база `f443022f` → принятый checkpoint `09a2a631` (дерево `fc949e53`, пост-публикационный `a972f20e`), `VERSION = "0.9.16"`, `0` байт diff в `src/skynet/kernel/*`, `win32.py`, `search.py`, `language.py`; `0` новых верхнеуровневых `src/skynet/*.py`, `4` модуля подпакета `skynet.nlu.*` сверены в `PYZ.pyz` (`658` модулей), `43` навыка `Windows.skills` / `53` всего, `strict_lab` и `R42` сохранены 100%.
- **Что реализовано (`policy == "ergonomic"`, 100% офлайн, `0` сторонних LLM/сетевых зависимостей):**
  1. Пакет [src/skynet/nlu/](../../src/skynet/nlu/__init__.py): `asr_heal.py` (анти-шум разрывов малого Vosk + `resolve_vosk_readings_v2()` по до `8` гипотезам, `SequenceMatcher >= 0.78`, автопринятие Уровней 0/1 вместо мёртвой `CORRECTION`, строгий `ASK` для всех 6 опасных Уровня 2, тег `[NLU v2 · VOSK-ЛЕЧЕНИЕ]`), `morphology.py` (вводные/модальные обёртки, инверсии `OV -> VO` по `entities.json`, относительная громкость `±N` через `win32.volume()`, доли времени `полчаса`/`полтора часа` и половины часа `полпервого..полдвенадцатого` без `no_agreement`, щит отрицаний/условий/`RECORDING_MENTION`), `chains_v2.py` (Умная очередь 2.0 + `Partial Chain Honesty`).
  2. Быстрый пропуск повторного 0,7-с прохода в `Speech.readings()`, честный экранный и голосовой итог `"<ответы> Выполнено команд: M из N. Не удалось понять: «…»."` (запрет `"Все команды выполнены"`), блокировка фокус-шагов после нераспознанного шага, динамический пересчёт относительной громкости в очереди, `--collect-submodules skynet.nlu` в `ops/package.py` и словарь пинов `NLU_V2` в `verification/audit.py`.
- **Артефакты и публикация (`http://127.0.0.1:38742/v1/lab/`, `catalog-0.9.16-425dbe5260c4`):**
  - Стенд `D:\SkynetVS-Lab\Desktop0916-Lab-20261221`, слот `slot-3ddb24a17be1`, `--pin` `66c2a671f76b8060bf9d2b68bf0ec63f6f1190c50070de0d21cb74df8b7a390a`.
  - `SkynetVS.zip`: `191 231 057` Б (`687` файлов), SHA-256 `425dbe5260c4da092d533783105a50304c7fd9e7afca459cabcdbfde70117bd0`; `SkynetVS.exe`: `5 890 592` Б, SHA-256 `aea02eda5d188eac4920c2801085877a102ede9f74fdf2ffb203590fb169172e`; `release.json` SHA-256 `329268da6c0a2771c8dc4dcec3d136768aa19fb0364ea58a0f46d60e2730c2b5`; дельта `0.9.15 → 0.9.16`: `6 271 554` Б (`5,98 МиБ`), SHA-256 `dce391a2422a5908758724fa8a8570b7f30c934d906b8649c8a44785f3ee1692`; контейнер `skynetvs-updates-1` `healthy` `abd45e73...`; квитанция `D:\SkynetVS-Lab\publish-lab-0916-425dbe5260c4\published.json`.
- **Проверки и живые находки владельца:** Этап А — `desktop0916_checks.py` (`6/6`, `102` фразы за `p95=0,106 мс`, 5-шаговая цепочка `p95=4,635 мс`, `0` ложных на `38` запрещённых и `105/105` `RECORDING_MENTION`), `desktop0915`..`091a`, `sv.py test` (`161 980`, `p95=8,94 мс`), `sv.py evidence`, `verify`/`restore`/`contents`/`probe`/`cycle`/`desktop096_checks --exe`. Этап Б (авторизованный прогон Win11, `42,88 с`): время, напоминание на `08:30`, громкость `100% → 90% → 100%`, частичная очередь `2 из 3`, `блок нот открой -> напиши`, живой запуск EXE (`922 мс`, `exit_code=0`, `0` подкаталогов `R42`). По итогам эксплуатации на `0.9.16` зафиксированы **3 входные находки к `0.9.17`** (см. §3 и [backlog.md](backlog.md): `R26`, `I01`, `R24`). [Доказательства 0.9.16 Lab](../desktop/evidence/desktop-0916-lab.json).

### Desktop 0.9.15 Lab (`build71-lab-0915` · Anti-Ratchet `AudioDucker 2.0` и автолечение канала)
- **Git и поставка:** база `19dc89fe` → принятый checkpoint `1074cc0a` (дерево `63fe7ee8`), `0` байт diff в `kernel/*`, `win32.py`, `search.py`.
- **Что реализовано:** (1) в `ducking.py` — жёсткое исключение системных звуков Windows и любых процессов `_EXCLUDED_HELPER_EXES` (`skynetvs.exe`, `piper.exe` и др.), постоянная память базовой громкости по `app_key` в `duck_state.json` (TTL `86400 с`) против «храповика» `100% -> 22% -> 5% -> 1%`, `restore_before_app_close()` до `WM_CLOSE` в `desktop_shell.py`, автолечение своего WASAPI-канала `heal_own_session_volume()` (`< 0.25` / `mute` → `1.0`); (2) замена фразы обновления на `"Загружаю и устанавливаю обновление."` и отдельный тег `[ЭХО КОЛОНОК · ИГНОР]` в `Speech.addressed(stop_only=True)`.
- **Артефакты и проверки:** `SkynetVS.zip` `191 180 835` Б, SHA-256 `e5b553a0ce6bb694d6a224bbf04cf9c30e9bf6fc0a827ec12f6092ed6c76b480`, `SkynetVS.exe` SHA-256 `0baf499da80d53d5ce0affafa34d8c53157ba636cdd7ad9dd90a1bf136cc1ef8`, дельта `5,93 МиБ`, `catalog-0.9.15-e5b553a0ce6b` сохранён на сервере для отката. Живая приёмка Win11 (`12,64 с`): системные звуки не затронуты (`1.000`), `heal_own_session_volume` восстановило `0.05 -> 1.00`, живой EXE `906 мс` (`rc=0`). Ограничение: внешний кластер Microsoft Edge TTS давал `NoAudioReceived` на холодной новой фразе (чистый переход на `piper.exe`). [Доказательства 0.9.15 Lab](../desktop/evidence/desktop-0915-lab.json).

---

## 2. Быстрый старт нового чата и состояние стендов

1. Прочитайте [AGENTS.md](../../AGENTS.md) целиком до маркера конца файла и текущее поручение владельца.
2. Запросите контекст затронутого домена (`< 100 мс`) вместо обхода всего репозитория:
~~~powershell
git status --short --branch; git rev-parse HEAD
.\.venv\Scripts\python.exe -I -S -B ops/context.py --list
.\.venv\Scripts\python.exe -I -S -B ops/context.py <domain>
.\.venv\Scripts\python.exe -I -B -X utf8 sv.py evidence
~~~
3. **Базовые стенды на `D:\SkynetVS-Lab` (сохранять, не удалять активные/резервные слоты):**
   - `B16-afe96736`: базовый стенд (`active slot-313507a12468` `build49`, `previous slot-cb651611a285` `build48`, а также `build21`/`build22` для `continuity` и `disputes`).
   - `Desktop0917-Lab-20261222` (активный релиз `build73-lab-0917`, слот `slot-94fe72185917`), `Desktop0916-Lab-20261221` (резервный стенд, слот `slot-3ddb24a17be1`).
   - Хранилище весов `C:\Project\SkynetVS\models` ведётся по [models.md](../desktop/models.md); архивные `joblib`, `.env`, личный профиль владельца и `main` вне изменений.
4. **Границы доказательств и живых тестов:** `WAITING`/`SUBMITTED` не доказывают эффект, `UNKNOWN` запрещает повтор, `R42` запрещает подкаталоги в `foundation-*`. Любой живой тест на Windows 11 проводится строго после предварительного разрешения Сергея в изолированном профиле на `D:\SkynetVS-Lab`; старые однократные live-скрипты без нового разрешения не запускать.

---

## 3. Следующий проверяемый шаг · `Desktop 0.9.18 Lab` (Этап 2, Шаг 2.3)

Следующий целевой релиз по [Дорожной карте](roadmap.md) — **`Desktop 0.9.18 Lab` (Этап 2, Шаг 2.3)**:
1. **Контекстная память диалога (`60 с`):** короткие продолжения с опорой на предыдущий ход (*«закрой его»*, *«нет, на 10 минут»*, *«ещё погромче»*) строго в рамках `A2`, с обязательным `ASK` для Уровня 2 и 100% сохранением `strict_lab`.
2. **Пользовательские голосовые сценарии-макросы в профиле:** составные личные команды (рабочий/игровой сценарий), сохраняемые в профиле владельца при всех обновлениях `Lab`.
3. **Мост экспорта одобренных уроков из установленного `.exe` в JSON:** контролируемый перенос подтверждённых владельцем уроков для дообучения корпуса `sv-nlu-v2` с проверяемым происхождением и отзывом в 1 клик (`A4`, `I09`), а также наблюдение за повседневной эксплуатацией `0.9.17 Lab` (дельта-обновление `8,12 МиБ`, `sv-nlu-v2` и живой запуск игр/программ из Атласа).
