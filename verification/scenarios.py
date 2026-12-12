"""Independent expected changes. No app imports."""
APP = ("открой блокнот",)
DICT = ("включи диктовку",)
MUTE = ("выключи звук",)
PLAY = ("включи музыку",)
REMIND = ("напомни через 3 минуты проба",)

# setup, command, expected field and value. Compare all remaining state unchanged.
CASES = {
    "OPEN_APP": ((),APP[0],"windows",["notepad"]),
    "CLOSE_APP": (APP,"закрой блокнот","windows",[]),
    "CLOSE_ACTIVE_WINDOW": (APP,"закрой окно","windows",[]),
    "SET_VOLUME": ((),"громкость 37","level",37),
    "VOLUME_UP": ((),"громче","level",55),
    "VOLUME_DOWN": ((),"тише","level",45),
    "MUTE": ((),MUTE[0],"muted",True),
    "UNMUTE": (MUTE,"включи звук","muted",False),
    "MUSIC_PLAY": ((),PLAY[0],"playing",True),
    "MUSIC_PAUSE": (PLAY,"поставь музыку на паузу","playing",False),
    "MUSIC_PREV": ((),"предыдущий трек","track",3),
    "MUSIC_NEXT": ((),"следующий трек","track",2),
    "MUSIC_RESTART": ((),"трек сначала","restarts",1),
    "CREATE_REMINDER": ((),REMIND[0],"reminder",{"deadline":1180,"body":"проба"}),
    "CANCEL_REMINDER": (REMIND,"отмени напоминание","reminder",None),
    "DICTATION_MODE_ON": ((),DICT[0],"dictation",True),
    "DICTATION_MODE_OFF": (DICT,"выключи диктовку","dictation",False),
    "APPEND_DRAFT": (DICT,"открой блокнот","draft","открой блокнот"),
}
NAMES = ("лист счёт текст сеть окно замысел заметки расчёт почта лента "
         "план сумма список поиск макет журнал цифры записи обзор сайт "
         "чай кофе печь бег зарядка тренировка тест ужин отдых обед "
         "пауза работа чтение музыка стирка прогулка урок разминка игра встреча").split()
