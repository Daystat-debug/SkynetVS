# A1 · матрица входов и эффектов

Снимок — принятый A0. Каждая строка задаёт границу отсечения на стенде. Путь до символа ищется в `symbols` инвентаризации, все синтаксические вызовы с координатами — в `calls`. Относительные имена модулей начинаются от `modules/`, кроме main, desktop_preview и desktop/cognitive/worker. Проверки в последней колонке лежат в `tools/`. Они указывают первую точку проверки, без утверждения о прогоне каждого теста или наличии полного покрытия.

В голосовом маршруте V последовательность такова — `main.main → stt_producer → handle_phrase_event → PhraseEventProcessor.process_phrase → handle_command_text → CommandProcessor.process → handle_command_runtime`. Команда из окна и фраза после обращения сходятся в процессоре. При старте через Qt добавляется `desktop_preview.run → Window.run_runtime → main(desktop=session)`. Ветка R проходит через Router.reply → Actions.handle, ветка E через Router.execute → Actions.execute. Подтверждение C может напрямую вызвать E. Таймер и относительная громкость используют собственные порты при штатной композиции. Ключи навыков перечислены один раз, дополнительные переходы отмечены знаком +.

## Реестр

| Вход | Навык | Риск | Порт или граница | Наблюдение на стенде и требуемый внешний контроль | Адресная проверка |
|---|---|---|---|---|---|
| V E | OPEN_APP OPEN_TASK_MANAGER | запуск процесса | actions._open_app actions._exec_open_task_manager | перехват dispatch, нужен экземпляр окна | eval_actions_desktop_host_v1 |
| V E | OPEN_SETTINGS OPEN_FOLDER | открытие URI или файла | actions._exec_open_settings actions._exec_open_folder | dispatch, нужен путь и окно | eval_actions_registry |
| V E | OPEN_DEVELOPER_TASK | отдельный процесс, запись run | developer_task_ui_launcher.open | dispatch, проверить комплект и изоляцию | eval_actions_desktop_host_v1 |
| V E | OPEN_URL SEARCH_WEB SEARCH_YOUTUBE | передача запроса | actions._exec_open_url actions._exec_search_web actions._exec_search_youtube | dispatch, URI и согласие до открытия | eval_actions_registry |
| V E | CLOSE_APP CLOSE_ACTIVE_WINDOW | потеря работы, WM_CLOSE или завершение процесса | actions._exec_close_app actions._exec_close_active_window | dispatch, сверить конкретное окно и сохранение | eval_actions_desktop_host_v1 |
| V E | LOCK_SCREEN | блокировка | actions._exec_lock_screen | dispatch, состояние сеанса | eval_actions_registry |
| V C E | EMPTY_RECYCLE_BIN | удаление | actions._exec_empty_recycle_bin | pending, да и нет, перехват до shell32 | eval_confirmation_runtime |
| V C E | EXIT_SKYNETVS RESTART_SKYNETVS | остановка и перезапуск | runtime/voice_lifecycle.request runtime/voice_lifecycle.schedule_restart_after_exit | pending, проверить факт остановки и единственный новый процесс | eval_confirmation_runtime |
| V E | PRESS_ENTER PRESS_BACKSPACE PRESS_TAB | ввод в чужое окно | desktop/typing_service.press_enter desktop/typing_service.press_backspace desktop/typing_service.press_tab | dispatch, проверить фокус и содержимое | eval_dictation_runtime |
| V | DICTATION_MODE_ON DICTATION_MODE_OFF | изменение режима | runtime/mode_manager.enter_dictation_mode runtime/mode_manager.exit_dictation_mode | состояние ModeManager и отмена таймера окна | eval_command_runtime |
| V E | SCREENSHOT | захват изображения и запись | desktop/screenshot.make_screenshot | перехват и инъекция ошибки, нужен новый декодируемый файл | eval_command_decision |
| V E | START_SCREEN_RECORDING START_AUDIO_RECORDING STOP_RECORDING | запись голоса и экрана | desktop_recording.execute_voice desktop_recording.command | dispatch, READY, завершение и файл | test_desktop_spoken_commands |
| V | RECORDING_MENTION | ложная активация | nlu.predict | различать верхнюю метку и итоговое None | eval_nlu_risk_guard |
| V | SET_TIMER CANCEL_TIMER | изменение расписания | timer_action_runtime.prepare timer_action_runtime.execute timer_service.start timer_service.cancel | prepare и dispatch, проверить ID и дедлайн | eval_timer_action_runtime |
| V R | TIMER_STATUS | устаревший ответ | timer_service.status | отсечь чтение, проверить оставшееся время | eval_timer_service |
| V E | CREATE_REMINDER CANCEL_REMINDER | запись личных данных | reminder_repository.add reminder_repository.remove | dispatch, проверить запись и задание | eval_reminder_service |
| V R | LIST_REMINDERS | оглашение личных данных | reminder_service.list_all | подмена чтения, сверить владельца | eval_reminder_actions |
| V | VOLUME_UP VOLUME_DOWN | относительное изменение | volume_action_runtime.prepare volume_action_runtime.execute audio_control.change_volume | prepare и dispatch, сверить устройство и уровень | eval_volume_action_runtime |
| V E | SET_VOLUME MUTE UNMUTE | звук | audio_control.set_volume audio_control.mute audio_control.unmute | dispatch, проверить уровень и mute | eval_audio_control_actions |
| V E | AUDIO_OUTPUT_TOGGLE AUDIO_OUTPUT_HEADPHONES AUDIO_OUTPUT_SPEAKERS | выбор устройства | audio_output.AudioOutputControl | dispatch, прочитать фактическое устройство | eval_audio_output_actions |
| V E | MUSIC_PLAY MUSIC_PAUSE MUSIC_NEXT MUSIC_PREV MUSIC_RESTART | инверсия или повтор медиаклавиши | media_control.play_pause media_control.next_track media_control.prev_track | dispatch, сверить медиасессию, трек и состояние | eval_actions_registry |
| V R | SHOW_IP WEATHER | сеть и оглашение | actions._get_local_ip actions._get_public_ip weather_service.get_current_weather | reply_port, не обращаться во внешнюю сеть | eval_command_processor |
| V R | ACTIVE_WINDOW_INFO SYSTEM_STATUS | раскрытие состояния | desktop/window_context_service.get_active_window_info main.collect_and_publish_runtime_health | reply_port, проверить окно и актуальность | eval_runtime_service_health_command |
| V R | GREET | речь | reply_builder.build_reply_text | текст запроса речи | eval_command_runtime |
| V | STOP_TALKING STOP_LISTEN | путаница режимов | speech_interrupt.handle_phrase_while_tts_speaking phrase_event_processor.process_phrase | только классификация после STT, нужна проверка состояния вывода и окна | eval_speech_interrupt |
| V | START_LEARNING | сохранение ошибочного урока | learning/voice_learning_entry_port.VoiceLearningEntryPort learning/voice_learning_labeled_store.ConfirmedLearningOutbox | только командная проекция, проверить согласие GREET отдельно | eval_command_learning |
| Микрофон или probe | +аудиовход | устройство и ложная активация | main.stt_producer stt_vosk.listen_phrases desktop_vosk.worker stt_whisper.refine_pcm | подача текста, аудио и необязательные уточнения отключены | eval_stt_lifecycle |
| Таймаут окна | +фрагменты | позднее событие | main.schedule_cmd_timeout main.handle_cmd_timeout_event | вызов отмены перехвачен, проверить токен | eval_command_window_runtime |
| Диктовка до V | +прямой ввод | обход Router | dictation_runtime.handle_dictation_phrase desktop/typing_service.type_text | полностью отсечён, нужны проверки клавиш и фокуса | eval_dictation_runtime |
| Ожидание согласия | +подтверждение | повтор команды | confirmation_runtime.handle_pending_confirmation_phrase | реальный обработчик к имитатору, pending очищен | eval_confirmation_runtime |
| Повтор | +история | повтор после срока | router.preprocess dialog_state.get_last | проверка на 1 и 3600 секундах | eval_command_processor |
| V и обучение | +файлы событий | персональные данные | learning/learning_memory.log_command core/logger.event core/logger.inbox runtime_observation_trace.observation | наблюдатель вместо файлов | eval_command_learning |
| Добровольная диагностика | +очередь | БД и HTTP | diagnostic_sync/client.Outbox diagnostic_sync/client.Sender | исключена, проверить согласие и COMMIT | test_diagnostic_sync |
| Фон | +таймер | сигнал после отмены | main.on_timer_fired main.handle_timer_fired_event | нет потока, проверить ID и TTS | eval_timer_service |
| Фон | +напоминание | потеря уведомления | reminder_service.restore main.on_reminder_fired main.handle_reminder_fired_event | нет хранилища, отдельно сверить доставку | eval_reminder_service |
| Фон | +мониторинг | запись отчёта | main.handle_runtime_health_monitor_poll runtime_service_health_monitor.poll_if_due | опрос исключён, проверить переходы | eval_runtime_service_health_monitor |
| V, сигналы и пример | +речь | звук, приглушение, сеть, дочерние процессы | speech_io.say tts_edge.speak_blocking desktop_speech.render desktop_piper.play_wave | только speech_request, нужен факт воспроизведения и восстановления звука | eval_tts_runtime |
| Qt или второй запуск | +сеанс | IPC, окно, пауза и выход | desktop_session.request_show desktop_session.toggle desktop_window.exit_app desktop_window.open_logs | GUI исключён, проверить маркер паузы и эпоху | test_desktop_spoken_commands |
| Qt настройки | +ввод и голос | профиль и звук | desktop_voice_dialog.store desktop_voice_dialog.listen desktop_voice.save desktop_input.save | GUI исключён, проверить повторное чтение и звук | eval_tts_settings |
| Qt настройки | +импорт | копирование модели | desktop_voice_dialog.import_model desktop_vosk_store.install | отключено, сверить состав и версию | test_desktop_spoken_commands |
| Qt кнопки записи | +запись без V | устройство, процесс и файл | desktop_recording.command desktop_recording.stop desktop_recording.finished desktop_recording.open_drafts | исключено, проверить файл и черновик | test_desktop_spoken_commands |
| Qt чат, Ctrl+Return | +вопрос | SQLite и QProcess | desktop_chat.submit desktop_chat.abort desktop_chat.complete desktop/cognitive/worker.main | исключено, проверить запись истории, таймаут и границу чтения | architecture_a1/check |
| Qt обновления | +выдача и откат | сеть, ZIP, слот и запуск | desktop_update_panel.start desktop_updates.download desktop_slots.commit desktop_manager.run_manager | закрыто, нужны изолированные слоты | architecture_a1/check |
| CLI Desktop | +установка и служебные режимы | загрузка ресурсов, очистка и профили | desktop_preview.run desktop_small_vosk.ensure desktop_installation.remove_packages desktop_preview_check.exercise | закрыто, запуск приложения запрещён | architecture_a1/check |
| Ручной скрипт | +импорт test.py | немедленный ввод | desktop/typing_service.type_text | не импортировать, проверяется статически | architecture_a1/check |

Все физические порты по умолчанию закрыты. Для строк без поданного события проверена привязка исходника. Если путь не описан, разрешён только статический разбор. Запрещены автоматическое подключение нового порта, импорт ручной утилиты и присвоение факта эффекта по возврату имитатора. При изменении закреплённого исходного дерева проигрыватель останавливается до импорта приложения.

Отдельные точки риска при переносе — обработчик согласия, ввод диктовки и кнопки записи вне обычного процессора. Речь и сеть возможны уже при построении ответа. Единственный найденный явный QShortcut в исследованных модулях — Ctrl+Return в чате. Регистрация глобальных горячих клавиш в изученной композиции не найдена. Подробности внешнего процесса Developer Tasks, системных обработчиков Windows, сторонних библиотек и нативных вызовов за границей адаптеров не получали динамического допуска.
