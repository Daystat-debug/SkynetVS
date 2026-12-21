"""Owner-facing text for checked outcomes only. Keep technical codes in the journal."""

VERIFIED = {
    "LOCK_SCREEN":"Windows подтвердила блокировку этого сеанса.",
    "OPEN_APP":"Окно приложения открыто.","OPEN_FOLDER":"Папка открыта.",
    "OPEN_TASK_MANAGER":"Диспетчер задач открыт.","CLOSE_APP":"Выбранное окно закрыто.",
    "CLOSE_ACTIVE_WINDOW":"Выбранное окно закрыто.","SCREENSHOT":"Снимок сохранён в профиле.",
    "SET_VOLUME":"Громкость установлена.","VOLUME_UP":"Сделала громче.","VOLUME_DOWN":"Сделала тише.",
    "MUTE":"Звук выключен.","UNMUTE":"Звук включён.","AUDIO_OUTPUT_TOGGLE":"Аудиовыход изменён.",
    "AUDIO_OUTPUT_HEADPHONES":"Звук переключён на наушники.","AUDIO_OUTPUT_SPEAKERS":"Звук переключён на колонки.",
    "MUSIC_PLAY":"Воспроизведение началось.","MUSIC_PAUSE":"Воспроизведение приостановлено.",
    "MUSIC_NEXT":"Трек сменился.","MUSIC_PREV":"Трек сменился.","MUSIC_RESTART":"Позиция возвращена к началу трека.",
    "APPEND_DRAFT":"Текст вставлен.","PRESS_ENTER":"Добавлена новая строка.",
    "PRESS_BACKSPACE":"Текст удалён.","PRESS_TAB":"Добавлена табуляция.",
    "START_LEARNING":"Открыла память.","STOP_LISTEN":"Прослушивание команд остановлено.",
    "STOP_TALKING":"Озвучивание остановлено.","EMPTY_RECYCLE_BIN":"Корзина пуста.",
    "CREATE_REMINDER":"Напоминание сохранено.","CANCEL_REMINDER":"Напоминание отменено.",
    "DICTATION_MODE_ON":"Диктовка включена.","DICTATION_MODE_OFF":"Диктовка выключена.",
    "START_SCREEN_RECORDING":"Идёт запись экрана.","START_AUDIO_RECORDING":"Идёт запись звука.",
    "STOP_RECORDING":"Запись завершена. Файл в папке профиля.","EXPORT_RECORDING":"Копия сохранена.",
}
VERIFIED_BROWSER_MEDIA = {
    "MUSIC_PLAY":"Видео запущено.",
    "MUSIC_PAUSE":"Видео поставлено на паузу.",
    "MUSIC_NEXT":"Переключила на следующее видео.",
    "MUSIC_PREV":"Вернула предыдущее видео.",
    "MUSIC_RESTART":"Видео перемотано в начало.",
}
REFUSALS = {
    "console_unavailable":"Не удалось проверить локальный сеанс Windows.",
    "console_locked":"Этот сеанс уже заблокирован.",
    "console_busy":"Перед блокировкой завершите запись или диктовку и дождитесь остановки звука.",
    "no_observation":"Не удалось надёжно определить состояние. Повторите запрос.",
    "unsupported":"Не удалось однозначно разобрать команду.",
    "target_reply":"Не удалось однозначно определить цель. Повторите команду целиком.",
    "site_not_enabled":"Этого адреса нет в каталоге и списке разрешённых сайтов сеанса.",
    "provider_reply":"Поиск отменён. Укажите один из предложенных сервисов в ответ на вопрос.",
    "search_reply":"Поиск отменён. Для ответа начните со слова «запрос».",
    "network_disabled":"Сеть отключена в настройках этого сеанса.",
    "recording_disabled_or_busy":"Проверьте разрешение на запись и наличие активной записи.",
    "choose_audio_source":"Для записи звука выберите источник: включите «Микрофон записи» и/или «Системный звук» в разделе «Окна и запись».",
    "microphone_not_allowed":"Запись с микрофона не включена. Отметьте «Включить микрофон записи» в разделе «Окна и запись».",
    "loopback_not_allowed":"Запись системного звука не включена. Отметьте «Включить системный звук» в разделе «Окна и запись».",
    "silent_audio":"Запись звука без источника невозможна — включите микрофон или системный звук.",
    "wrong_recording":"Сейчас идёт другой режим записи. Используйте общую команду «Останови запись».",
    "configure_outputs":"Выберите два разных выхода в настройках и сохраните выбор.",
    "output_missing":"Выход недоступен. Обновите список устройств и выберите нужный заново.",
    "output_changed":"Назначение или уровень звука изменились. Проверьте выходы Windows.",
    "unknown_output":"Для переключения нужен единый основной и мультимедийный выход из выбранной пары. Назовите выход явно.",
    "copy_busy":"Дождитесь сохранения копии. Команда не поставлена в очередь.",
    "window_busy":"Идёт проверка окна. Следующая команда не поставлена в очередь.",
    "window_cancelled":"Проверка окна прекращена.",
    "close_busy":"Идёт проверка закрытия окна. Следующая команда не поставлена в очередь.",
    "launch_busy":"Идёт проверка запуска. Следующая команда не поставлена в очередь.",
    "launch_cancelled":"Подготовка отменена. Запрос на запуск не отправлен.",
    "no_audio":"Сейчас нет активной реплики или приёма команд.",
    "ambiguous_stop":"Что остановить? Для ответа выберите «Замолчи», для приёма команд — «Перестань слушать».",
    "enter_mode":"Слово «ввод» переносит строку только при диктовке. Для выбранного поля скажите «Нажми Enter».",
    "no_listener":"Сейчас я не слушаю команды.",
    "no_playback":"Сейчас нет активной реплики.",
    "audio_busy":"Дождитесь проверки остановки звука.",
    "media_busy":"Дождитесь ответа плеера. Новая команда не сохранена.",
    "media_cancelled":"Поиск плеера остановлен. Команда не отправлена.",
    "network_busy":"Дождитесь завершения сетевого запроса. Команда не поставлена в очередь.",
    "configure_weather":"Для погоды выберите город и разрешите сеть.",
    "focus_mismatch":"Активное окно не совпало с выбранным. Закрытие отменено.",
    "screens_disabled":"Разрешите снимки экранов на странице «Окна и запись».",
    "display_layout":"Не удалось надёжно определить область снимка.",
    "image_write":"Не удалось подготовить новый файл снимка.",
    "select_target":"Сначала привяжите окно на странице «Окна и запись».",
    "select_single_edit":"Выберите доступное поле Edit или RichEdit на странице «Окна и запись».",
    "single_line":"Поле не поддерживает переносы строк.",
    "stale_target":"Цель или разрешение изменились. Проверьте настройки и повторно выберите цель.",
    "selection":"Проверьте границы выделения в поле ввода.",
    "ambiguous_reminder":"Подходит несколько напоминаний. Уточните день или текст во вкладке «Напоминания».",
    "reminder_reply":"Ничего не отменено. Повторите запрос и выберите один номер.",
    "no_reminder":"Подходящего напоминания нет.","duplicate_reminder":"На это время уже есть такое напоминание.",
    "duration":"Проверьте срок. Он должен оставаться в будущем при подтверждении.",
    "bin_disabled":"Очистка корзины отключена. Для неё нужно отдельное разрешение в настройках.",
    "bin_empty":"В корзине нет объектов для удаления.",
    "bin_limit":"Состав корзины превышает предел проверки или недоступен. Проверьте её в Windows.",
    "recycle_bin":"Не удалось надёжно сверить состав корзины. Проверьте её в Windows.",
    "system_disabled":"Системные действия отключены.",
    "expired_or_untrusted":"Вопрос устарел или условия изменились. Повторите команду целиком.",
    "late_voice":"Время проверки расшифровки истекло.",
    "changed":"Состояние изменилось или истёк срок подтверждения.",
    "disabled_or_unresolved":"Действие заблокировано. Проверьте диагностику.",
    "developer_ui_unavailable":"В этой сборке нет режима разработки.",
    "media_session_unavailable":"Нет активного проигрывателя.",
    "yandex_music_unavailable":"Яндекс Музыка сейчас не запущена или в ней не выбран трек.",
    "browser_media_unavailable":"В браузере сейчас нет открытого видео или плеера.",
    "changed_session":"Сеанс проигрывателя изменился. Команда отменена.",
    "media_not_ready":"Не удалось определить трек или состояние проигрывателя.",
    "media_unsupported":"Проигрыватель сейчас не поддерживает эту команду.",
    "media_seek_unavailable":"Нет надёжной позиции для перемотки к началу трека.",
    "unchanged":"Нужное состояние уже установлено.",
    "package_identity":"Не удалось подтвердить, какому приложению принадлежит окно.",
    "protected":"Для этого окна закрытие недоступно.",
    "program_changed":"Программа изменилась. Выберите её окно и проверьте привязку заново.",
    "restricted_program":"Выберите локальную программу с графическим окном.",
    "wrong_app":"Это окно другой программы. Проверьте выбор.",
    "unbound_program":"Такого имени нет. Привяжите программу в разделе «Окна и запись».",
    "window_changed":"Окно изменилось. Обновите список и выберите окно заново.",
    "application_unavailable":"Не удалось найти программу.",
    "select_completed_recording":"Выберите завершённую запись на странице «Окна и запись».",
    "no_completed_recordings":"Завершённых записей пока нет.",
    "no_external_window":"Откройте окно программы, куда нужно ввести текст.",
    "no_active_window":"Нет открытого внешнего окна для закрытия.",
    "recording_entry":"Сведения о записи повреждены. Проверьте файл в папке профиля.",
    "recording_changed":"Запись изменилась. Копирование отменено.",
    "export_destination":"Нужно новое имя с исходным расширением в разрешённой папке. Замена файлов запрещена.",
    "export_space":"На диске назначения недостаточно места.",
    "local_folder":"Выберите существующую папку локального диска без ссылок.",
    "not_recording":"Активной записи нет.",
    "recording_busy":"Дождитесь проверки записи. Новая команда не сохранена.",
    "already_open":"Эта папка уже открыта в Проводнике.",
    "unavailable":"Эта команда сейчас недоступна.",
    "discord_unavailable":"Discord не найден на этом компьютере.",
    "device_unavailable":"Устройство или системная служба сейчас недоступны.",
    "missing_directory":"Указанная папка не найдена.",
    "invalid_site":"Проверьте адрес сайта — укажите корректное доменное имя.",
    "empty_query":"Укажите текст для поиска.",
    "dictation_required":"Сначала включите режим диктовки.",
    "app_not_open":"Это приложение сейчас не открыто.",
    "multiple_app_windows":"Открыто несколько окон этого приложения. Выберите нужное на странице «Окна и запись».",
    "window_reply":"Назовите номер окна из списка (например, «первое» или «второе») или выберите его кнопкой.",
    "activation":"Не удалось запустить приложение через Windows.",
    "review_required":"Действие заблокировано до сверки предыдущей операции в разделе «Диагностика».",
}


def windows_ask_reply(result):
    if not isinstance(result,dict):
        return "Подтвердить действие?"
    preview = result.get("preview")
    if not isinstance(preview,dict):
        preview = {}
    skill = str(preview.get("skill") or result.get("skill") or "")
    if skill=="CLOSE_APP":
        raw_target = str(preview.get("target") or "")
        lines = [ln.strip() for ln in raw_target.splitlines() if ln.strip()]
        if "Выбранное окно" in lines[:-1]:
            return "Закрыть выбранное окно?"
        if lines and lines[0].startswith("Окно приложения · "):
            dyn_title = lines[0].removeprefix("Окно приложения · ").strip()
            if dyn_title:
                return f"Закрыть окно {dyn_title}?"
        exe_prefix = ""
        for ln in lines:
            if " · #" in ln:
                exe_prefix = ln.split(" · #",1)[0].strip()
                break
        tail = lines[-1] if lines and " · #" not in lines[-1] else ""
        ident = (tail+" "+exe_prefix if (tail or exe_prefix) else raw_target).lower()
        if "notepad.exe" in ident or "windowsnotepad" in ident:
            return "Закрыть окно Блокнота?"
        if "explorer.exe" in ident:
            return "Закрыть окно Проводника?"
        if "calculatorapp.exe" in ident or "calc.exe" in ident or "windowscalculator" in ident:
            return "Закрыть окно Калькулятора?"
        if "chrome.exe" in ident:
            return "Закрыть окно браузера?"
        if "discord.exe" in ident:
            return "Закрыть окно Discord?"
        if "taskmgr.exe" in ident:
            return "Закрыть Диспетчер задач?"
        return "Закрыть выбранное окно?"
    if skill=="CLOSE_ACTIVE_WINDOW":
        raw_target = str(preview.get("target") or "")
        if raw_target.startswith("Активное окно · "):
            ident = raw_target.lower()
            if "notepad.exe" in ident or "windowsnotepad" in ident or "блокнот" in ident:
                return "Закрыть окно Блокнота?"
            if "explorer.exe" in ident or "проводник" in ident:
                return "Закрыть окно Проводника?"
            if "calculatorapp.exe" in ident or "calc.exe" in ident or "калькулятор" in ident:
                return "Закрыть окно Калькулятора?"
            if ("chrome.exe" in ident or "msedge.exe" in ident or "firefox.exe" in ident
                    or "browser.exe" in ident or "браузер" in ident):
                return "Закрыть окно браузера?"
            if "discord.exe" in ident or "discord" in ident:
                return "Закрыть окно Discord?"
            if "taskmgr.exe" in ident or "диспетчер задач" in ident:
                return "Закрыть Диспетчер задач?"
        return "Закрыть активное окно?"
    if skill=="EMPTY_RECYCLE_BIN":
        return "Очистить корзину безвозвратно?"
    if skill=="LOCK_SCREEN":
        return "Заблокировать экран Windows?"
    if skill=="EXIT_SKYNETVS":
        return "Завершить работу помощника?"
    if skill=="RESTART_SKYNETVS":
        return "Перезапустить помощника?"
    if skill=="START_SCREEN_RECORDING":
        return "Начать запись экрана?"
    if skill=="START_AUDIO_RECORDING":
        return "Начать запись звука?"
    if skill=="EXPORT_RECORDING":
        return "Сохранить копию записи?"
    if skill=="APPEND_DRAFT" or skill.startswith("PRESS_"):
        return "Применить изменение в тексте?"
    return "Подтвердить действие?"


def submitted_reply(result):
    if not isinstance(result,dict) or result.get("status")!="SUBMITTED":
        return None
    skill = result.get("skill")
    if skill=="OPEN_URL":
        target = str(result.get("target") or "").lower()
        if "youtube.com" in target or target=="youtube":
            return "Открываю YouTube."
        return "Открываю сайт в браузере."
    if skill=="OPEN_SETTINGS":
        return "Открываю параметры Windows."
    if skill=="SEARCH_WEB":
        return "Открываю поиск в Google."
    if skill=="SEARCH_YOUTUBE":
        return "Открываю поиск на YouTube."
    return None


def message(result,default,*,ergonomic=False):
    if result.get("code")=="capture_start":
        return ("Запускаю запись. До проверки готовности запуск можно отменить."
                if result["status"]=="WAITING" else "Идёт подготовка записи. Для отмены нажмите кнопку остановки.")
    if result.get("code")=="capture_not_sent":
        return "Запись не запущена. Проверьте разрешения и свободное место."
    if result.get("code")=="capture_unconfirmed":
        return "Запуск не подтверждён. Возможна частичная запись. Проверьте файл в профиле и диагностику."
    if result.get("skill")=="STOP_RECORDING":
        if result["status"]=="WAITING":
            return "Завершаю запись. Проверю файл перед сохранением в библиотеке."
        if result["status"]=="UNKNOWN":
            return "Завершение записи не подтверждено. Проверьте процесс, файл в профиле и диагностику."
        if result.get("code")=="recording_not_sent":
            return "Запрос остановки не отправлен. Проверьте состояние записи."
    if result.get("code")=="window_lookup":
        return "Проверяю, какое окно было на переднем плане."
    if result.get("code")=="close_lookup":
        return "Сверяю окно и программу. Для закрытия потребуется подтверждение."
    if result["status"]=="WAITING" and result.get("code")=="close_busy":
        return "Проверяю окно. После отправки запроса закрытие нельзя отменить из помощника."
    if result.get("code")=="close_not_sent":
        return "Запрос на закрытие не отправлен. Проверьте выбор окна и условия подтверждения."
    if result["status"]=="UNKNOWN" and result.get("skill") in {"CLOSE_APP","CLOSE_ACTIVE_WINDOW"}:
        return "Закрытие не подтверждено. Проверьте окно, диалог сохранения и диагностику. Повтора не было."
    if result.get("code")=="launch_lookup":
        return "Проверяю программу. Для запуска потребуется подтверждение."
    if result["status"]=="WAITING" and result.get("code")=="launch_busy":
        return "Повторно сверяю программу. После отправки запроса дождитесь проверки окна."
    if result.get("code")=="launch_not_sent":
        return "Запрос на запуск не отправлен. Проверьте программу и условия подтверждения."
    if result["status"]=="UNKNOWN" and result.get("skill") in {"OPEN_APP","OPEN_TASK_MANAGER"}:
        return "Запуск не подтверждён. Проверьте окно, системные запросы и диагностику. Повтора не было."
    if result["status"]=="WAITING" and result.get("code")=="audio_busy":
        return "Проверяю остановку прослушивания." if result["skill"]=="STOP_LISTEN" else "Проверяю остановку реплики."
    if result.get("code")=="audio_not_sent":
        if result.get("skill")=="STOP_LISTEN":
            return ("Команда остановки не отправлена. Новое прослушивание автоматически не начнётся. "
                    "Если микрофон ещё активен, нажмите «Остановить звук».")
        return "Остановка не отправлена. Сеанс завершился или условия изменились."
    if result["status"]=="UNKNOWN" and result.get("skill") in {"STOP_LISTEN","STOP_TALKING"}:
        return "Остановка не подтверждена. Проверьте звук и диагностику. Повтора не было."
    if result.get("code")=="media_lookup":
        return "Проверяю трек и доступные команды. Для действия потребуется подтверждение."
    if result["status"]=="WAITING" and result.get("code")=="yandex_music_launch":
        return "Запускаю Яндекс Музыку…"
    if result["status"]=="WAITING" and result.get("code")=="media_busy":
        return "Сверяю плеер перед отправкой. После отправки отмена недоступна."
    if result.get("code")=="bin_not_sent":
        return "Запрос на удаление не отправлен. Проверьте корзину и условия подтверждения."
    if result["status"]=="UNKNOWN" and result.get("skill")=="EMPTY_RECYCLE_BIN":
        return "Очистка не подтверждена. Часть объектов могла быть удалена. Проверьте корзину и диагностику. Повтора не было."
    if result.get("code")=="media_not_sent":
        return "Команда плееру не отправлена. Запрос отменён или условия изменились."
    if result.get("skill")=="EXPORT_RECORDING":
        if result["status"]=="WAITING":
            return "Проверяю запись и сохраняю копию. До завершения новые действия приостановлены."
        if result.get("code")=="copy_cancelled":
            return "Копирование остановлено до сохранения файла."
        if result["status"]=="UNKNOWN":
            return "Сохранение не подтверждено. Проверьте папку назначения и операцию в диагностике. Повтора не было."
    if result["status"]=="UNKNOWN" and result.get("skill") in {"WEATHER","SHOW_IP"}:
        if result.get("code")=="read_discarded":
            return "Ответ отброшен. Запрос мог дойти до сервиса. Сверьте операцию в диагностике."
        return "Не удалось проверить ответ. Повтора не было. Сверьте операцию в диагностике."
    if result["status"]=="UNKNOWN" and result.get("skill")=="LOCK_SCREEN":
        return "Блокировка не подтверждена. Проверьте сеанс вручную и сверьте операцию в диагностике. Повтора не было."
    if result["status"]=="UNKNOWN" and result.get("skill","").startswith("MUSIC_"):
        return "Изменение не подтверждено. Проверьте проигрыватель и операцию в диагностике. Повтора не было."
    if result["status"]=="UNKNOWN" and result.get("skill","").startswith("AUDIO_OUTPUT_"):
        return "Выходы могли измениться частично. Проверьте все три назначения в диагностике. Повтора не было."
    if result.get("skill")=="SCREENSHOT":
        if result["status"]=="UNKNOWN":
            return "Снимок не подтверждён. Проверьте папку профиля и диагностику. Повтора не было."
        if result["status"]=="SUCCEEDED" and result.get("value"):
            return VERIFIED["SCREENSHOT"]+" "+result["value"]
    if result["status"]=="SUCCEEDED":
        if result.get("media_domain")=="browser" and result.get("skill") in VERIFIED_BROWSER_MEDIA:
            return VERIFIED_BROWSER_MEDIA[result["skill"]]
        return VERIFIED.get(result.get("skill"),default)
    if ergonomic and result.get("status")=="ASK" and result.get("code")=="windows":
        return windows_ask_reply(result)
    if result.get("followup",{}).get("code")=="ask_window" or (
            result.get("code")=="ask_window" and isinstance(result.get("preview"),(list,tuple))):
        items = result["followup"]["preview"] if result.get("followup",{}).get("code")=="ask_window" else result["preview"]
        lines = [f"{i}. {item['title']}" for i,item in enumerate(items,1)]
        return "Какое окно закрыть?\n"+"\n".join(lines)+"\nВыберите кнопкой или скажите «первое», «второе»."
    if result.get("followup",{}).get("code")=="ask_reminder":
        import time
        items = result["followup"]["preview"]
        lines = [f"{i}. "+time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(r["deadline"]))+" · "+r["body"]
                 for i,r in enumerate(items,1)]
        return "Какое напоминание отменить?\n"+"\n".join(lines)+"\nОтветьте, например, «номер два»."
    if result.get("filtered") and not result["value"]:
        return "По этому запросу напоминаний нет."
    if result["status"]=="SUBMITTED" and ergonomic:
        natural = submitted_reply(result)
        if natural:
            return natural
    if result["status"]=="DENIED":
        code = result["code"]
        if code=="app_not_installed":
            return str(result.get("display_message") or "Эта программа на этом компьютере не установлена.")
        if code in REFUSALS:
            return REFUSALS[code]
        if ergonomic:
            return "Действие не выполнено. Проверьте условия и повторите попытку."
        return "Действие отклонено. Код "+code
    if result["status"]=="ANSWER" and result.get("skill")=="TIMER_STATUS":
        seconds = result["value"]
        return f"Осталось секунд — {seconds}." if seconds else "Активного таймера нет."
    return default


_MONTHS_GEN = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


def filter_today_reminders(items,*,now=None):
    from datetime import datetime
    ref_date = (datetime.fromtimestamp(now) if now is not None else datetime.now()).date()
    return [it for it in items if datetime.fromtimestamp(it["deadline"]).date()==ref_date]


def format_reminders_spoken(items,*,now=None,limit=380):
    from datetime import datetime
    if not items:
        return "Напоминаний нет."
    ref_date = (datetime.fromtimestamp(now) if now is not None else datetime.now()).date()
    parts = []
    for item in items:
        dt = datetime.fromtimestamp(item["deadline"])
        delta = (dt.date()-ref_date).days
        if delta==0:
            day_label = "Сегодня"
        elif delta==1:
            day_label = "Завтра"
        elif delta==2:
            day_label = "Послезавтра"
        else:
            day_label = f"{dt.day} {_MONTHS_GEN[dt.month-1]}"
        body = str(item.get("body") or "").strip().rstrip(".")
        sentence = f"{day_label} в {dt.hour:02}:{dt.minute:02} — {body}."
        candidate = (" ".join(parts)+" "+sentence) if parts else sentence
        if len(candidate)<=limit:
            parts.append(sentence)
        else:
            if not parts:
                parts.append(sentence[:max(1,limit-1)].rstrip()+"…")
            break
    return " ".join(parts)


def spoken_reply(result,display,*,ergonomic=False):
    """Keep long lists on the screen. Only a bounded utterance can enter TTS."""
    if ergonomic and result.get("status")=="ASK" and result.get("code")=="windows":
        preview = result.get("preview") if isinstance(result.get("preview"),dict) else {}
        ask_skill = str(preview.get("skill") or result.get("skill") or "")
        if ask_skill=="EMPTY_RECYCLE_BIN":
            return "Очистить корзину безвозвратно? Скажите «Подтверждаю очистку» или «Отмена»."
        if ask_skill in ("CLOSE_APP","CLOSE_ACTIVE_WINDOW") and isinstance(display,str):
            if any("A"<=ch<="Z" or "a"<=ch<="z" for ch in display):
                from .native import spoken_app_name_ru
                if display.startswith("Закрыть окно ") and display.endswith("?"):
                    inner = display[len("Закрыть окно "):-1].strip()
                    if inner:
                        return f"Закрыть окно {spoken_app_name_ru(inner)}?"
                return spoken_app_name_ru(display)
    if ergonomic and result.get("status")=="SUCCEEDED":
        skill = result.get("skill")
        action = result.get("action")
        if action=="SET_TIMER" or skill=="SET_TIMER":
            return "Таймер запущен."
        if action=="CREATE_REMINDER" or skill=="CREATE_REMINDER":
            return VERIFIED["CREATE_REMINDER"]
        if action=="CANCEL_REMINDER" or skill=="CANCEL_REMINDER":
            return VERIFIED["CANCEL_REMINDER"]
    if result.get("skill")=="SCREENSHOT" and result["status"]=="SUCCEEDED":
        return VERIFIED["SCREENSHOT"]
    if result.get("code")=="ask_window" or result.get("followup",{}).get("code")=="ask_window":
        return "Открыто несколько окон. Какое закрыть?"
    if result.get("code")=="ask_provider":
        names = {"Google":"Гугл","YouTube":"Ютуб"}
        return "Где искать? "+" или ".join(names[n] for n in result["preview"]["providers"])+"?"
    if result.get("followup",{}).get("code")=="ask_reminder":
        import time
        rows = result["followup"]["preview"]
        names = ("Первое","второе","третье")
        # Use a single distinguishing attribute. Reading all titles can consume the whole turn.
        times = [time.localtime(r["deadline"]) for r in rows]
        for details in ([r["day"] for r in rows],
                        [time.strftime("в %H:%M",t) for t in times],
                        [r["body"] for r in rows]):
            if not all(details) or len({s.casefold().replace("ё","е") for s in details})!=len(rows):
                continue
            text = "Какое отменить? "+", ".join(name+" "+detail for name,detail in zip(names,details))+"."
            if len(text)<=64:
                return text
        return "Назовите номер из списка на экране."
    if result.get("skill")=="ACTIVE_WINDOW_INFO" and result.get("status")=="ANSWER":
        if ergonomic:
            app_label = str(result.get("app_label") or "").strip()
            if app_label:
                from .native import spoken_app_name_ru
                return f"Активно окно: {spoken_app_name_ru(app_label)}."
        return "Сведения об окне показаны в помощнике."
    if result.get("skill")=="SYSTEM_STATUS" and result.get("status")=="ANSWER":
        return result["summary"]
    if result.get("skill")=="SHOW_IP" and result.get("status")=="SUCCEEDED":
        return "Результат показан в окне помощника."
    if result.get("status")=="ANSWER" and result.get("skill")=="LIST_REMINDERS":
        items = result["value"]
        if ergonomic:
            if not items:
                return "По этому запросу напоминаний нет." if result.get("filtered") else "Напоминаний нет."
            now_ts = result.get("clock_now")
            if len(items)<=3 or result.get("filtered"):
                return format_reminders_spoken(items,now=now_ts,limit=380)
            today_count = len(filter_today_reminders(items,now=now_ts))
            return f"Всего напоминаний — {len(items)}, на сегодня — {today_count}. Озвучить на сегодня или все?"
        if items:
            import time
            first = items[0]  # Host orders the single snapshot by deadline.
            local = time.localtime(first["deadline"])
            month = _MONTHS_GEN[local.tm_mon-1]
            when = f"{local.tm_mday} {month} в {local.tm_hour:02}:{local.tm_min:02}:{local.tm_sec:02}"
            prefix = "Напоминание" if len(items)==1 else f"Всего напоминаний — {len(items)}. Первое в списке"
            return f"{prefix} на {when}. {first['body']}"
    if result.get("status")=="DENIED":
        code = str(result.get("code") or "")
        if code=="app_not_installed":
            return str(
                result.get("spoken_message")
                or result.get("display_message")
                or "Эта программа на этом компьютере не установлена."
            )
        if code in REFUSALS:
            return REFUSALS[code]
        if isinstance(display,str) and display.startswith("Действие отклонено. Код "):
            return "Действие не выполнено. Проверьте условия и повторите попытку."
    if len(display)>400:
        return "Ответ слишком длинный для озвучивания. Полный текст в окне помощника."
    return display


def argument_hint(intent):
    """Describe parsed fields only. Never resolve a device, profile fact or external request."""
    from .intents import ReminderQuery
    from .search import PROVIDERS
    from .targets import DOMAIN,ITEM
    kind,value = intent.skill,intent.value
    if kind=="SCREENSHOT" and value:
        from .snapshots import LABEL
        return "Снимок · "+LABEL[value]
    if kind=="CLOSE_ACTIVE_WINDOW":
        return ("Закрыть только при совпадении активного и выбранного окна" if value=="foreground"
                else "Закрыть выбранное окно")
    if intent.lookup or not value:
        return ""
    if kind in ("MUSIC_PLAY","MUSIC_PAUSE","MUSIC_NEXT","MUSIC_PREV","MUSIC_RESTART") and value=="browser":
        labels = {
            "MUSIC_PLAY":"продолжить",
            "MUSIC_PAUSE":"пауза",
            "MUSIC_NEXT":"следующее",
            "MUSIC_PREV":"предыдущее",
            "MUSIC_RESTART":"сначала",
        }
        return "Видео в браузере · "+labels[kind]
    if isinstance(value,ReminderQuery):
        verb = "Отмена напоминания" if kind=="CANCEL_REMINDER" else "Поиск напоминаний"
        mode = "полный текст" if value.exact else "слова"
        return " · ".join(v for v in (verb,value.day,f"{mode} «{value.phrase}»" if value.phrase else "") if v)
    if kind=="ASK_PROVIDER":
        return f"Поиск · «{value}» · нужно выбрать сервис"
    if kind in PROVIDERS:
        return f"Поиск в {PROVIDERS[kind]} · «{value}»"
    if kind=="SET_VOLUME":
        return f"Громкость · {value}%"
    if kind=="SET_TIMER":
        from .kernel.language import parse
        m = parse(value)
        if m.act=="set":
            return f"Установка таймера · {m.seconds} с"
        if m.act=="ask_unit":
            return f"Таймер · {m.number} · нужны единицы времени"
    if kind=="CANCEL_TIMER":
        return "Отмена текущего таймера"
    if kind in DOMAIN:
        if isinstance(value,str) and value.startswith("dyn:"):
            from .nlu.app_atlas import dynamic_app_info
            ent,inst = dynamic_app_info(value)
            title = inst.title if inst is not None else (ent.title if ent is not None else value.removeprefix("dyn:"))
        else:
            title = ITEM.get(value,{}).get("title",value.removeprefix("host:"))
        verb = "Закрыть" if kind=="CLOSE_APP" else "Открыть"
        return f"{verb} · {title}"
    return ""


def answer_hint(question,text):
    """Use the same typed slot or timer resolver as submission. This is display only."""
    from .kernel.language import parse,resolve
    from .temporal import timer_reply
    if not text.isprintable() or not 1<=len(text)<=256:
        return ""
    kind,slot = question
    if kind in {"ask_unit","ask_duration"}:
        m = resolve(parse(timer_reply(text) if kind=="ask_duration" else text),dict(kind=kind,number=slot))
        if m.act=="withdraw":
            return "Отозвать запрос таймера"
        if m.act=="set" and 0<m.seconds<=86400:
            return f"Установка таймера · {m.seconds} с"
        return ""
    intent = slot.fill(text)
    if not intent:
        return ""
    if kind=="ask_window":
        i = int(intent.value.removeprefix("choice:"))
        title = slot.titles[i] if 0<=i<len(slot.titles) and slot.titles[i] else ""
        suffix = f" · «{title}»" if title else ""
        return f"Закрытие окна № {i+1}"+suffix
    if kind=="ask_reminder":
        i = slot.ids.index(intent.value.removeprefix("id:"))
        day = " · "+slot.days[i] if slot.days[i] else ""
        return f"Отмена напоминания № {i+1}"+day
    return argument_hint(intent)


def preview(result):
    proposal = result.get("preview",{})
    action = proposal.get("skill","")
    target = proposal.get("target")
    if action in ("CREATE_REMINDER","CANCEL_REMINDER") and isinstance(target,dict):
        verb = "Сохранить" if action=="CREATE_REMINDER" else "Отменить"
        return f"{verb} напоминание?\n{target['local']}\n{target['body']}"
    if action in ("SEARCH_WEB","SEARCH_YOUTUBE"):
        from urllib.parse import parse_qsl,urlsplit
        site = urlsplit(target)
        [(key,value)] = parse_qsl(site.query,strict_parsing=True)
        return f"Передать запрос браузеру?\n{site.hostname}\n«{value}»\n{target}"
    if result.get("code") in ("queue_example","withdraw_example","use_example"):
        subject = f"«{proposal['text']}» → Приветствие · {proposal['context']}"
        if result["code"]=="withdraw_example":
            return "Удалить пример из очереди?\n"+subject
        if result["code"]=="use_example":
            return ("Перенести пример из очереди в личные фразы?\n"+subject+
                    "\nПоявится ответ при точном совпадении. Веса модели не изменятся.")
        return ("Сохранить этот голосовой пример в очереди?\n"+subject+
                "\nСохранится только текст. Привязка не включится, модель не изменится.")
    if result.get("code")=="learn":
        if proposal["kind"]=="phrase":
            from .knowledge import phrase_label
            return (f"Сохранить фразу в профиле · {proposal['context']}?\n"
                    f"«{proposal['name']}» → {phrase_label(proposal['value'])}\n"
                    "Точное совпадение. Для таймера и действий потребуется отдельное подтверждение.")
        return f"Запомнить привязку в {proposal['context']}?\n{proposal['name']} → {proposal['value']}"
    if result.get("code")=="replace":
        return result["message"]+"\n"+str(proposal.get("seconds",""))+" с"
    closing = action in ("CLOSE_APP","CLOSE_ACTIVE_WINDOW")
    lines = ["Закрыть одно окно? Проверьте несохранённые данные." if closing else result["message"],action]
    if target:
        lines.append(str(target))
    if proposal.get("context"):
        lines.append("Контекст · "+proposal["context"])
    if proposal.get("evidence"):
        lines.append("Основания · "+", ".join(proposal["evidence"]))
    return "\n".join(lines)
