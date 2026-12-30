"""Natural Russian spoken reply variation in two UX paces (ergonomic policy only).

- Active strictly when `policy == "ergonomic"` (`strict_lab` and canonical `VERIFIED` stay untouched).
- Ring anti-repeat (`deque(maxlen=4)` per category) guarantees the same phrase never repeats twice in a row.
- Two paces:
  * `gaming`: crisp 1-3 word responses (auto-engaged when a fullscreen app or Atlas game is in foreground,
    or explicitly selected in voice preferences).
  * `conversational`: calm, natural Skynet phrasing for regular desktop use (default).
- Every template is exported via `all_bank_phrases()` for inclusion in `skynet-voice-v1`.
"""
from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import threading

VALID_REPLY_PACES: tuple[str, ...] = ("auto", "conversational", "gaming")

# First phrase in `conversational` matches the canonical response so single-turn behavior stays predictable,
# while consecutive calls rotate smoothly with ring anti-repeat (`deque(maxlen=4)`).
REPLY_CATALOG: dict[str, dict[str, tuple[str, ...]]] = {
    "wake": {
        "conversational": (
            "Слушаю.",
            "На связи.",
            "Да, слушаю.",
            "Слушаю вас.",
            "Я здесь.",
        ),
        "gaming": (
            "Слушаю.",
            "На связи.",
            "Да.",
            "Готова.",
        ),
    },
    "thanks": {
        "conversational": (
            "Пожалуйста.",
            "Всегда пожалуйста.",
            "Рада помочь.",
            "Обращайтесь.",
        ),
        "gaming": (
            "Пожалуйста.",
            "Не за что.",
            "Принято.",
            "Готово.",
        ),
    },
    "greet": {
        "conversational": (
            "Здравствуйте!",
            "Привет! Чем помочь?",
            "Скайнет на связи.",
            "Рада вас слышать.",
        ),
        "gaming": (
            "На связи.",
            "Привет.",
            "Готова к работе.",
            "Слушаю.",
        ),
    },
    "volume_up": {
        "conversational": (
            "Сделала громче.",
            "Прибавила звук.",
            "Громкость увеличена.",
            "Добавила громкости.",
        ),
        "gaming": (
            "Сделала громче.",
            "Громче.",
            "Прибавила.",
            "Готово.",
        ),
    },
    "volume_down": {
        "conversational": (
            "Сделала тише.",
            "Убавила звук.",
            "Громкость снижена.",
            "Приглушила звук.",
        ),
        "gaming": (
            "Сделала тише.",
            "Тише.",
            "Убавила.",
            "Готово.",
        ),
    },
    "set_volume": {
        "conversational": (
            "Громкость установлена.",
            "Уровень громкости задан.",
            "Готово, громкость настроена.",
            "Звук отрегулирован.",
        ),
        "gaming": (
            "Готово.",
            "Принято.",
            "Установила.",
            "Громкость задана.",
        ),
    },
    "mute": {
        "conversational": (
            "Звук выключен.",
            "Звук приглушён.",
            "Без звука.",
            "Отключила звук.",
        ),
        "gaming": (
            "Звук приглушён.",
            "Без звука.",
            "Отключила.",
            "Готово.",
        ),
    },
    "unmute": {
        "conversational": (
            "Звук включён.",
            "Вернула звук.",
            "Звук снова активен.",
            "Включила звук.",
        ),
        "gaming": (
            "Звук включён.",
            "Вернула звук.",
            "Включила.",
            "Готово.",
        ),
    },
    "audio_headphones": {
        "conversational": (
            "Звук переключён на наушники.",
            "Перевела звук на наушники.",
            "Вывод на наушники активен.",
            "Наушники подключены.",
        ),
        "gaming": (
            "Наушники.",
            "На наушниках.",
            "Готово.",
            "Принято.",
        ),
    },
    "audio_speakers": {
        "conversational": (
            "Звук переключён на колонки.",
            "Перевела звук на колонки.",
            "Вывод на колонки активен.",
            "Колонки включены.",
        ),
        "gaming": (
            "Колонки.",
            "На колонках.",
            "Готово.",
            "Принято.",
        ),
    },
    "audio_toggle": {
        "conversational": (
            "Аудиовыход изменён.",
            "Переключила выход звука.",
            "Звук переведён.",
            "Готово, выход сменён.",
        ),
        "gaming": (
            "Выход сменён.",
            "Переключила.",
            "Готово.",
            "Принято.",
        ),
    },
    "timer_set": {
        "conversational": (
            "Таймер запущен.",
            "Засекла время.",
            "Таймер пошёл.",
            "Отсчёт запущен.",
        ),
        "gaming": (
            "Таймер запущен.",
            "Засекла.",
            "Пошёл.",
            "Принято.",
        ),
    },
    "timer_cancel": {
        "conversational": (
            "Таймер отменён.",
            "Остановила таймер.",
            "Сбросила отсчёт.",
            "Таймер снят.",
        ),
        "gaming": (
            "Таймер снят.",
            "Сбросила.",
            "Отменено.",
            "Готово.",
        ),
    },
    "reminder_created": {
        "conversational": (
            "Напоминание сохранено.",
            "Записала напоминание.",
            "Хорошо, напомню вовремя.",
            "Готово, сохранила.",
        ),
        "gaming": (
            "Записала.",
            "Сохранила.",
            "Принято.",
            "Готово.",
        ),
    },
    "reminder_cancelled": {
        "conversational": (
            "Напоминание отменено.",
            "Удалила напоминание.",
            "Сняла напоминание.",
            "Готово, отменено.",
        ),
        "gaming": (
            "Отменено.",
            "Удалила.",
            "Сняла.",
            "Готово.",
        ),
    },
    "music_play": {
        "conversational": (
            "Воспроизведение началось.",
            "Включила музыку.",
            "Продолжаю воспроизведение.",
            "Музыка играет.",
        ),
        "gaming": (
            "Играет.",
            "Включила.",
            "Продолжила.",
            "Готово.",
        ),
    },
    "music_pause": {
        "conversational": (
            "Воспроизведение приостановлено.",
            "Поставила на паузу.",
            "Музыка на паузе.",
            "Пауза включена.",
        ),
        "gaming": (
            "Пауза.",
            "Приостановлено.",
            "Остановила.",
            "Готово.",
        ),
    },
    "music_next": {
        "conversational": (
            "Трек сменился.",
            "Следующий трек.",
            "Переключила дальше.",
            "Включила следующий.",
        ),
        "gaming": (
            "Дальше.",
            "Следующий.",
            "Переключила.",
            "Готово.",
        ),
    },
    "music_prev": {
        "conversational": (
            "Предыдущий трек.",
            "Вернула прошлый трек.",
            "Переключила назад.",
            "Трек возвращён.",
        ),
        "gaming": (
            "Назад.",
            "Предыдущий.",
            "Вернула.",
            "Готово.",
        ),
    },
    "screenshot": {
        "conversational": (
            "Снимок сохранён и скопирован в буфер обмена.",
            "Скриншот готов и скопирован.",
            "Снимок экрана сохранён.",
            "Готово, снимок в буфере.",
        ),
        "gaming": (
            "Скриншот готов.",
            "Снимок сохранён.",
            "Скопировано.",
            "Готово.",
        ),
    },
    "recording_screen": {
        "conversational": (
            "Идёт запись экрана.",
            "Запись экрана началась.",
            "Записываю экран.",
            "Захват экрана активен.",
        ),
        "gaming": (
            "Запись пошла.",
            "Пишу экран.",
            "Записываю.",
            "Принято.",
        ),
    },
    "recording_audio": {
        "conversational": (
            "Идёт запись звука.",
            "Запись звука началась.",
            "Записываю звук.",
            "Аудиозапись активна.",
        ),
        "gaming": (
            "Пишу звук.",
            "Запись пошла.",
            "Записываю.",
            "Принято.",
        ),
    },
    "recording_stop": {
        "conversational": (
            "Запись сохранена в папку Записи SkynetVS.",
            "Запись завершена и сохранена.",
            "Готово, запись остановлена.",
            "Файл записи сохранён.",
        ),
        "gaming": (
            "Запись сохранена.",
            "Остановлено.",
            "Готово.",
            "Сохранила.",
        ),
    },
    "queue_done": {
        "conversational": (
            "Все команды выполнены.",
            "Сценарий выполнен.",
            "Готово, все шаги завершены.",
            "Очередь команд выполнена.",
        ),
        "gaming": (
            "Готово.",
            "Выполнено.",
            "Всё сделано.",
            "Принято.",
        ),
    },
    "queue_stopped": {
        "conversational": (
            "Очередь остановлена.",
            "Выполнение прервано.",
            "Сценарий остановлен.",
            "Остановила очередь.",
        ),
        "gaming": (
            "Остановлено.",
            "Стоп.",
            "Прервано.",
            "Отбой.",
        ),
    },
    "cancelled": {
        "conversational": (
            "Отменено.",
            "Хорошо, отменяю.",
            "Действие отменено.",
            "Поняла, отбой.",
        ),
        "gaming": (
            "Отменено.",
            "Отбой.",
            "Принято.",
            "Снято.",
        ),
    },
    "open_app": {
        "conversational": (
            "Окно приложения открыто.",
            "Приложение запущено.",
            "Готово, открыла.",
            "Запуск выполнен.",
        ),
        "gaming": (
            "Открыла.",
            "Запустила.",
            "Готово.",
            "Принято.",
        ),
    },
    "close_app": {
        "conversational": (
            "Выбранное окно закрыто.",
            "Окно закрыто.",
            "Готово, закрыла.",
            "Приложение закрыто.",
        ),
        "gaming": (
            "Закрыто.",
            "Закрыла.",
            "Готово.",
            "Принято.",
        ),
    },
    "error_generic": {
        "conversational": (
            "Не удалось выполнить команду.",
            "Команда не сработала.",
            "Не получилось выполнить действие.",
            "Действие не выполнено.",
        ),
        "gaming": (
            "Не вышло.",
            "Ошибка.",
            "Сбой.",
            "Недоступно.",
        ),
    },
    "unrecognized_command": {
        "conversational": (
            "Не удалось однозначно разобрать команду.",
            "Не удалось выполнить команду.",
            "Команда не сработала.",
            "Команда не распознана, сформулируйте иначе.",
            "Не поняла команду, повторите иначе.",
        ),
        "gaming": (
            "Команда не сработала.",
            "Не удалось выполнить команду.",
            "Не вышло.",
            "Не удалось однозначно разобрать команду.",
        ),
    },
    "help_drawer": {
        "conversational": (
            "Готово, открыла.",
            "Открыла.",
            "Готово.",
            "Открыла шпаргалку возможностей.",
        ),
        "gaming": (
            "Открыла.",
            "Готово.",
            "Принято.",
        ),
    },
}

_SKILL_TO_CATEGORY: dict[str, str] = {
    "GREET": "greet",
    "VOLUME_UP": "volume_up",
    "VOLUME_DOWN": "volume_down",
    "SET_VOLUME": "set_volume",
    "MUTE": "mute",
    "UNMUTE": "unmute",
    "AUDIO_OUTPUT_HEADPHONES": "audio_headphones",
    "AUDIO_OUTPUT_SPEAKERS": "audio_speakers",
    "AUDIO_OUTPUT_TOGGLE": "audio_toggle",
    "SET_TIMER": "timer_set",
    "CANCEL_TIMER": "timer_cancel",
    "CREATE_REMINDER": "reminder_created",
    "CANCEL_REMINDER": "reminder_cancelled",
    "MUSIC_PLAY": "music_play",
    "MUSIC_PAUSE": "music_pause",
    "MUSIC_NEXT": "music_next",
    "MUSIC_PREV": "music_prev",
    "SCREENSHOT": "screenshot",
    "START_SCREEN_RECORDING": "recording_screen",
    "START_AUDIO_RECORDING": "recording_audio",
    "STOP_RECORDING": "recording_stop",
    "OPEN_APP": "open_app",
    "CLOSE_APP": "close_app",
    "CLOSE_ACTIVE_WINDOW": "close_app",
}

_SHELL_EXCLUDED_IMAGES: frozenset[str] = frozenset({
    "explorer.exe",
    "shellexperiencehost.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "applicationframehost.exe",
    "skynetvs.exe",
    "skynetvsengine.exe",
    "dwm.exe",
    "lockapp.exe",
    "taskmgr.exe",
    "textinputhost.exe",
    "widgets.exe",
    "systemsettings.exe",
})

# Non-game desktop apps that often run borderless/fullscreen (browsers, messengers, IDEs, terminals, media).
# Intentionally excludes `javaw.exe` so fullscreen Minecraft is still detected as a game.
_NON_GAME_FOREGROUND_IMAGES: frozenset[str] = frozenset({
    # Browsers
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "browser.exe",
    "opera.exe",
    "brave.exe",
    "vivaldi.exe",
    "arc.exe",
    "waterfox.exe",
    "thorium.exe",
    # Messengers and calls
    "telegram.exe",
    "ayugram.exe",
    "unigram.exe",
    "discord.exe",
    "slack.exe",
    "teams.exe",
    "ms-teams.exe",
    "zoom.exe",
    "viber.exe",
    "whatsapp.exe",
    # IDEs, terminals, and productivity tools
    "antigravity.exe",
    "code.exe",
    "cursor.exe",
    "windsurf.exe",
    "webstorm64.exe",
    "idea64.exe",
    "pycharm64.exe",
    "clion64.exe",
    "rider64.exe",
    "goland64.exe",
    "phpstorm64.exe",
    "eclipse.exe",
    "devenv.exe",
    "windowsterminal.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "docker desktop.exe",
    "obsidian.exe",
    "notion.exe",
    "notepad.exe",
    "winword.exe",
    "excel.exe",
    "powerpnt.exe",
    "acrord32.exe",
    "acrobat.exe",
    "sumatrapdf.exe",
    # Media players and viewers
    "yandexmusic.exe",
    "spotify.exe",
    "vlc.exe",
    "mpc-hc64.exe",
    "mpc-be64.exe",
    "mpv.exe",
    "potplayermini64.exe",
    "potplayer64.exe",
    "kmplayer.exe",
    "photos.exe",
    "microsoft.photos.exe",
    "snippingtool.exe",
    "screenclippinghost.exe",
    "obs64.exe",
})

# Game launchers/stores that stay open in background without running a 3D game engine.
_GAME_LAUNCHER_EXCLUDED_IMAGES: frozenset[str] = frozenset({
    "steam.exe",
    "steamwebhelper.exe",
    "epicgameslauncher.exe",
    "epicwebhelper.exe",
    "battle.net.exe",
    "agent.exe",
    "eadesktop.exe",
    "eabackgroundservice.exe",
    "upc.exe",
    "ubisoftconnect.exe",
    "riotclientux.exe",
    "riotclientservices.exe",
    "riotclientuxrender.exe",
    "riotclientcrashhandler.exe",
    "leagueclient.exe",
    "leagueclientux.exe",
    "leagueclientuxrender.exe",
    "porofessor.exe",
    "porofessor standalone.exe",
    "overwolf.exe",
    "overwolfbrowser.exe",
    "blitz.exe",
    "u.gg.exe",
    "mobalytics.exe",
    "curseforge.exe",
    "vortex.exe",
    "modorganizer.exe",
    "goggalaxy.exe",
    "galaxyclient.exe",
    "galaxyclienthelper.exe",
    "bethesdanetlauncher.exe",
    "rsilauncher.exe",
    "hyp.exe",
    "genshinimpact_launcher.exe",
    "wgc.exe",
    "wargaminggamecenter.exe",
    "evelauncher.exe",
    "eve-online.exe",
    "playnite.desktopapp.exe",
    "playnite.fullscreenapp.exe",
    "launcher.exe",
    "rockstarlauncher.exe",
    "socialclubhelper.exe",
    "bsglauncher.exe",
    "lghub.exe",
    "nvidia overlay.exe",
    "nvidia app.exe",
    "geforceexperience.exe",
    "radeonsoftware.exe",
})

# Well-known 3D game client executables (supplements AppAtlas `kind == "game"` for background/windowed games).
_KNOWN_GAME_PROCESS_IMAGES: frozenset[str] = frozenset({
    "exefile.exe",  # EVE Online 3D client
    "league of legends.exe",
    "cs2.exe",
    "csgo.exe",
    "dota2.exe",
    "valorant-win64-shipping.exe",
    "escapefromtarkov.exe",
    "cyberpunk2077.exe",
    "witcher3.exe",
    "gta5.exe",
    "gta5_enhanced.exe",
    "rdr2.exe",
    "eldenring.exe",
    "baldursgate3.exe",
    "bg3.exe",
    "bg3_dx11.exe",
    "starfield.exe",
    "helldivers2.exe",
    "worldoftanks.exe",
    "worldofwarships64.exe",
    "warthunder.exe",
    "aces.exe",
    "wow.exe",
    "wowclassic.exe",
    "ffxiv_dx11.exe",
    "destiny2.exe",
    "r5apex.exe",
    "overwatch.exe",
    "fortniteclient-win64-shipping.exe",
    "tslgame.exe",
    "pathofexile.exe",
    "pathofexile_x64.exe",
    "pathofexilesteam.exe",
    "pathofexile2.exe",
    "diablo iv.exe",
    "starcitizen.exe",
    "stalker2-win64-shipping.exe",
    "warframe.x64.exe",
    "minecraft.windows.exe",
    "factorio.exe",
    "factorygame-win64-shipping.exe",
    "rustclient.exe",
    "dayz_x64.exe",
    "armareforgersteam.exe",
    "arma3_x64.exe",
    "squadgame.exe",
    "kingdomcome.exe",
    "kcd2.exe",
    "doom eternalx64vk.exe",
    "doometernalx64vk.exe",
    "pubg.exe",
    "rainbowsix.exe",
    "rainbowsix_vulkan.exe",
    "cod.exe",
    "bf2042.exe",
    "apex_legends.exe",
    "starwarsjedifallenorder.exe",
    "jedisf.exe",
    "hogwartslegacy.exe",
    "alanwake2.exe",
    "horizonforbiddenwest.exe",
    "godofwar.exe",
    "gowr.exe",
    "ghostoftsushima.exe",
    "spacemarine2.exe",
    "warhammer 40000 space marine 2 - retail.exe",
})

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_K32_PROC_QUERY = None


def _get_k32_proc_query():
    global _K32_PROC_QUERY
    if _K32_PROC_QUERY is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.QueryFullProcessImageNameW.argtypes = (
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        )
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        k32.CloseHandle.restype = wintypes.BOOL
        _K32_PROC_QUERY = k32
    return _K32_PROC_QUERY


def _get_foreground_window_info() -> tuple[int, str, bool]:
    """Return `(hwnd, exe_name_lower, is_fullscreen)` for the current Win32 foreground window (pure ctypes)."""
    if os.name != "nt":
        return (0, "", False)
    try:
        u32 = ctypes.windll.user32
        hwnd = int(u32.GetForegroundWindow() or 0)
        if not hwnd or not u32.IsWindowVisible(hwnd):
            return (0, "", False)
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value or pid.value == os.getpid():
            return (hwnd, "", False)

        # Check monitor coverage for fullscreen detection
        rect = wintypes.RECT()
        is_fs = False
        if u32.GetWindowRect(hwnd, ctypes.byref(rect)):
            mon = u32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            if mon:
                class _MONITORINFO(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD),
                    ]
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                if u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                    mr = mi.rcMonitor
                    w_ok = (rect.right - rect.left) >= (mr.right - mr.left) - 4
                    h_ok = (rect.bottom - rect.top) >= (mr.bottom - mr.top) - 4
                    pos_ok = abs(rect.left - mr.left) <= 4 and abs(rect.top - mr.top) <= 4
                    is_fs = bool(w_ok and h_ok and pos_ok)

        exe_low = ""
        try:
            k32 = _get_k32_proc_query()
            hproc = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid.value))
            if hproc:
                try:
                    buf_len = wintypes.DWORD(1024)
                    buf = ctypes.create_unicode_buffer(1024)
                    if k32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(buf_len)) and buf_len.value > 0:
                        exe_low = Path(buf.value).name.lower()
                finally:
                    k32.CloseHandle(hproc)
        except Exception:
            pass
        return (hwnd, exe_low, is_fs)
    except Exception:
        return (0, "", False)


def detect_gaming_foreground() -> bool:
    """Return True if an Atlas game (`kind == 'game'`) or a non-excluded fullscreen app owns the foreground."""
    hwnd, exe_low, is_fs = _get_foreground_window_info()
    if not hwnd or not exe_low or exe_low in _SHELL_EXCLUDED_IMAGES:
        return False
    if exe_low in _NON_GAME_FOREGROUND_IMAGES or exe_low in _GAME_LAUNCHER_EXCLUDED_IMAGES:
        return False
    try:
        from .app_atlas import lookup_atlas_by_image
        ent = lookup_atlas_by_image(exe_low)
        if ent is not None:
            return ent.kind == "game"
    except Exception:
        pass
    if exe_low in _KNOWN_GAME_PROCESS_IMAGES:
        return True
    return bool(is_fs and exe_low)


def _is_game_process_image_v2(exe_name: str) -> bool:
    """Classify whether an executable basename belongs to a running 3D game (strictly excluding 61 non-game apps & launchers)."""
    exe_low = Path(str(exe_name or "").strip()).name.lower()
    if not exe_low:
        return False
    if (
        exe_low in _SHELL_EXCLUDED_IMAGES
        or exe_low in _NON_GAME_FOREGROUND_IMAGES
        or exe_low in _GAME_LAUNCHER_EXCLUDED_IMAGES
    ):
        return False
    if exe_low in _KNOWN_GAME_PROCESS_IMAGES:
        return True
    try:
        from .app_atlas import lookup_atlas_by_image

        ent = lookup_atlas_by_image(exe_low)
        if ent is not None:
            return ent.kind == "game"
    except Exception:
        pass
    return False


def _enumerate_visible_window_images_v2() -> tuple[str, ...]:
    """Enumerate lowercase executable names of all visible top-level Win32 windows via pure ctypes (zero psutil)."""
    if os.name != "nt":
        return ()
    try:
        u32 = ctypes.windll.user32
        k32 = _get_k32_proc_query()
        my_pid = os.getpid()
        seen_pids: set[int] = set()
        images: list[str] = []

        enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd, _lparam) -> bool:
            try:
                if not hwnd or not u32.IsWindowVisible(hwnd):
                    return True
                pid = wintypes.DWORD(0)
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                pid_i = int(pid.value)
                if pid_i <= 0 or pid_i == my_pid or pid_i in seen_pids:
                    return True
                seen_pids.add(pid_i)
                hproc = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid_i)
                if not hproc:
                    return True
                try:
                    buf_len = wintypes.DWORD(1024)
                    buf = ctypes.create_unicode_buffer(1024)
                    if k32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(buf_len)) and buf_len.value > 0:
                        exe_low = Path(buf.value).name.lower()
                        if exe_low:
                            images.append(exe_low)
                finally:
                    k32.CloseHandle(hproc)
            except Exception:
                pass
            return True

        cb_ref = enum_proc_t(_cb)
        u32.EnumWindows(cb_ref, 0)
        return tuple(images)
    except Exception:
        return ()


def detect_running_game_process_v2(*, visible_images: tuple[str, ...] | list[str] | None = None) -> str:
    """Detect a running 3D game window even when backgrounded/windowed (e.g. after Alt+Tab into SkynetVS).

    Returns lowercase executable name (e.g. ``'exefile.exe'``) or ``''`` when no 3D game is running.
    """
    imgs = _enumerate_visible_window_images_v2() if visible_images is None else tuple(visible_images)
    for raw in imgs:
        exe_low = Path(str(raw or "").strip()).name.lower()
        if _is_game_process_image_v2(exe_low):
            return exe_low
    return ""


LIGHT_3D_MIN_FREE_VRAM_MIB = 9216.0
LIGHT_3D_MAX_GPU_UTIL_PCT = 60.0
LIGHT_3D_IDLE_PARK_SEC = 45.0


def detect_any_game_active_v2() -> bool:
    """Return True if a 3D game is either in the foreground OR running in a visible background/windowed state."""
    return bool(detect_gaming_foreground() or detect_running_game_process_v2())


def classify_gaming_load_level_v2(
    *,
    free_vram_mib: float | None = None,
    gpu_util_pct: float | None = None,
    hw_tier: int = 3,
    game_active: bool | None = None,
) -> str:
    """Classify 3-tier gaming GPU load: 'none' | 'light_3d' | 'heavy_3d'.

    - 'none': no active 3D game client (or only 2D launchers/overlays).
    - 'light_3d': real 3D game on Tier >= 3 with >= 9216 MiB free VRAM (outside Skynet LLM) and GPU util < 60%.
    - 'heavy_3d': heavy 3D game (< 9216 MiB free VRAM, >= 60% GPU util, unknown metrics, or Tier <= 2).
    """
    is_game = detect_any_game_active_v2() if game_active is None else bool(game_active)
    if not is_game:
        return "none"
    try:
        tier = int(hw_tier)
    except (TypeError, ValueError):
        return "heavy_3d"
    if tier < 3:
        return "heavy_3d"
    if free_vram_mib is None or gpu_util_pct is None:
        return "heavy_3d"
    try:
        free_v = float(free_vram_mib)
        util_v = float(gpu_util_pct)
    except (TypeError, ValueError):
        return "heavy_3d"
    if free_v >= LIGHT_3D_MIN_FREE_VRAM_MIB and util_v < LIGHT_3D_MAX_GPU_UTIL_PCT:
        return "light_3d"
    return "heavy_3d"


class ReplyVariantsV2:
    """Stateful ergonomic reply selector with per-category ring anti-repeat (`deque(maxlen=4)`)."""

    def __init__(self, *, history_len: int = 4) -> None:
        self._lock = threading.Lock()
        self._history_len = max(1, int(history_len))
        self._recent: dict[str, deque[str]] = {}
        self._cursor: dict[str, int] = {}

    def resolve_pace(self, preferred_pace: str = "auto", *, gaming_active: bool | None = None) -> str:
        pref = str(preferred_pace or "auto").strip().lower()
        if pref == "gaming":
            return "gaming"
        if pref == "conversational":
            return "conversational"
        is_gaming = detect_gaming_foreground() if gaming_active is None else bool(gaming_active)
        return "gaming" if is_gaming else "conversational"

    def pick(
        self,
        category: str,
        *,
        pace: str = "auto",
        gaming_active: bool | None = None,
        fallback: str = "",
        allowed: tuple[str, ...] | list[str] | set[str] | frozenset[str] | None = None,
    ) -> str:
        bucket = REPLY_CATALOG.get(category)
        if not bucket:
            return fallback
        resolved = self.resolve_pace(pace, gaming_active=gaming_active)
        options = bucket.get(resolved) or bucket.get("conversational") or ()
        if allowed is not None:
            allow_set = set(allowed)
            options = tuple(opt for opt in options if opt in allow_set)
        if not options:
            return fallback
        if len(options) == 1:
            return options[0]

        key = f"{category}:{resolved}"
        with self._lock:
            hist = self._recent.get(key)
            if hist is None:
                hist = deque(maxlen=self._history_len)
                self._recent[key] = hist
            start_idx = self._cursor.get(key, 0) % len(options)
            chosen: str | None = None
            chosen_idx = start_idx
            # 1st pass: strictly avoid anything in recent ring buffer
            for offset in range(len(options)):
                idx = (start_idx + offset) % len(options)
                cand = options[idx]
                if cand not in hist:
                    chosen = cand
                    chosen_idx = idx
                    break
            # 2nd pass (when len(options) <= maxlen): strictly avoid the immediately preceding phrase
            if chosen is None:
                last_used = hist[-1] if hist else None
                for offset in range(len(options)):
                    idx = (start_idx + offset) % len(options)
                    cand = options[idx]
                    if cand != last_used:
                        chosen = cand
                        chosen_idx = idx
                        break
            if chosen is None:
                chosen = options[start_idx]
                chosen_idx = start_idx
            hist.append(chosen)
            self._cursor[key] = (chosen_idx + 1) % len(options)
            return chosen

    def choose_for_outcome(
        self,
        raw: dict,
        default_phrase: str,
        *,
        ergonomic: bool,
        pace: str = "auto",
        gaming_active: bool | None = None,
    ) -> str:
        """Select a varied spoken phrase strictly in ergonomic mode; returns `default_phrase` unchanged otherwise."""
        if not ergonomic or not isinstance(raw, dict):
            return default_phrase
        status = str(raw.get("status") or "")
        skill = str(raw.get("skill") or raw.get("action") or "")
        if status == "ASK":
            # Never mutate Level-2 confirmation prompts
            return default_phrase
        if raw.get("media_domain") == "browser":
            # Preserve browser-specific video wording
            return default_phrase
        if status in ("SUCCEEDED", "ANSWER"):
            cat = _SKILL_TO_CATEGORY.get(skill)
            if cat:
                return self.pick(cat, pace=pace, gaming_active=gaming_active, fallback=default_phrase)
        return default_phrase

    def history(self, category: str, pace: str = "conversational") -> tuple[str, ...]:
        key = f"{category}:{pace}"
        with self._lock:
            hist = self._recent.get(key)
            return tuple(hist) if hist is not None else ()

    def reset(self) -> None:
        with self._lock:
            self._recent.clear()
            self._cursor.clear()


# Dynamic-only phrases rotated exclusively when ESpeech daemon is already warm (or cloud/Win voice is active),
# keeping the frozen offline `skynet-voice-v1` bank untouched (0 bytes diff).
_DYNAMIC_ONLY_VARIANTS: frozenset[str] = frozenset({
    "Команда не распознана, сформулируйте иначе.",
    "Не поняла команду, повторите иначе.",
    "Открыла шпаргалку возможностей.",
})


def all_bank_phrases() -> tuple[str, ...]:
    """Return all unique reply template phrases (conversational + gaming) for pre-baked voice bank."""
    seen: dict[str, None] = {}
    for paces in REPLY_CATALOG.values():
        for phrases in paces.values():
            for ph in phrases:
                clean = str(ph).strip()
                if clean and clean not in _DYNAMIC_ONLY_VARIANTS and clean not in seen:
                    seen[clean] = None
    return tuple(seen.keys())


_DEFAULT_VARIANTS = ReplyVariantsV2()


def get_reply_variants() -> ReplyVariantsV2:
    return _DEFAULT_VARIANTS
