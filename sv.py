"""SkynetVS operator console. Use Python or the Windows py launcher."""
import argparse
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parent
LAB = Path("D:/SkynetVS-Lab")
DEFAULT = LAB/"B16-afe96736"
PYTHON = LAB/"desktop-089/env/Scripts/python.exe"
COMMANDS = {
    "cognitive-v4-blind":"Cognitive Language v4 · проверить раздельные входы на открытом стенде",
    "cognitive-v4-teach":"Cognitive Language v4 · закрепить уроки учителя",
    "cognitive-v4-review":"Cognitive Language v4 · получить ответы без эталонов",
    "cognitive-v4-reference":"Cognitive Language v4 · структурированный контроль после ответов",
    "cognitive-v4-transfer":"Cognitive Language v4 · сравнить перенос и пересмотр правил",
    "cognitive-v4-dialogue":"Cognitive Language v4 · сверить диалоги и основания",
    "cognitive-v4-read":"Cognitive Language v4 · проверить чтения объяснений",
    "cognitive-v3-blind":"Cognitive Language v3 · проверить разделение внешних входов на открытых файлах",
    "cognitive-v3-teach":"Cognitive Language v3 · сеансы с отдельным учителем",
    "cognitive-v3-review":"Cognitive Language v3 · прогноз по закреплённым сеансам",
    "cognitive-v3-revision":"Cognitive Language v3 · проверить зависимые знания",
    "cognitive-v3-transfer":"Cognitive Language v3 · причинный контроль обучения",
    "cognitive-v3-space":"Cognitive Language v3 · проверить синтез отношений",
    "cognitive-v2-lifecycle":"Cognitive Language v2 · проверить отзыв, замену и слепой вход",
    "cognitive-v2-teach":"Cognitive Language v2 · сеансы с внешним имитатором",
    "cognitive-v2-review":"Cognitive Language v2 · прогнозы на парах рецензента",
    "cognitive-v2-induction":"Cognitive Language v2 · сравнить стратегии и вывод на парах плиток",
    "cognitive-v2-dialogue":"Cognitive Language v2 · продолжение диалога",
    "cognitive":"Cognitive Language · открытый опыт конкурирующих гипотез без моделей и исполнения",
    "cognitive-reason":"Cognitive Language · проверить вывод и вопросы без записи уроков",
    "cognitive-lessons":"Cognitive Language · сравнить уроки имитатора с отключением памяти и статическими путями",
    "doctor":"Проверить окружение и наличие ресурсов",
    "inventory":"Добавить реестр и отсутствующие копии в локальное хранилище",
    "models":"Показать локальные модели и проверить хеши",
    "train":"Обучить новый кандидат NLU без замены действующих весов",
    "prepare":"Подготовить изолированные ресурсы из 0.8.9 и хранилища",
    "large":"Добавить проверенную большую Vosk на стенд, без смены активной модели",
    "speech":"Проверить импорт Vosk и предварительное прослушивание без устройств",
    "migrate":"Показать копию 0.8.9 для переноса в новый профиль с подтверждением в Qt",
    "migration":"Проверить перенос синтетического профиля 0.8.9 и сбои на D:",
    "start":"Открыть Desktop в отдельном профиле на D:",
    "diagnose":"Пройти проверку интерфейса, голоса WAV, чата и таймера",
    "recycle":"Проверить согласие, подмену состава и исход очистки на искусственной корзине",
    "snapshots":"Проверить выбор области снимка, запись и подмену PNG на искусственных изображениях",
    "playback":"Проверить привязку медиасессии и результат перемотки без устройств",
    "finalize":"Проверить завершение тестового процесса и сверку M4A без захвата",
    "media":"Собрать проверку дорожек и создать синтетические MP4 и M4A без устройств",
    "audio":"Создать десять синтетических WAV без микрофона и колонок",
    "dialogue":"Подготовить дополнительные синтетические WAV для проверки обращения",
    "acoustics":"Сравнить распознавание диктовки и команд на искусственной речи без устройств",
    "dictation":"Сопоставить команды с обращением и правку диктовки без устройств и внешней записи",
    "repair":"Проверить ручное исправление распознавания на синтетической речи без устройств",
    "alternatives":"Сопоставить варианты расшифровки на синтезе без исполнения команд",
    "interruptions":"Проверить отмену синтеза, прерывание ответа и остановку дежурства без устройств",
    "voice-cycle":"R23 · Пройти голосовой цикл в Qt на искусственном входе и выходе без устройств",
    "passage":"R24 · Сверить готовые расшифровки, аргументы и просмотр без распознавателя и исполнения",
    "cadence":"Сравнить непрерывное и интервальное ожидание на WAV без микрофона",
    "experience":"Проверить речь, очередь, экспорт и отзывчивость Qt при задержке сервиса без сети",
    "forms":"Сопоставить 86 точных команд Desktop 0.8.9, проверить отказы и остановку дежурства без устройств",
    "levels":"Проверить пять команд громкости, отказ повтора и возврат на тестовом выходе без устройств",
    "packaged-apps":"С разрешения проверить EXE и исходники на скрытом рабочем столе с окнами стенда",
    "apps":"Проверить запуск и закрытие собственных тестовых окон Win32 без активации",
    "close-guard":"R38 · Проверить закрытие на подменных окнах и новых профилях без обращения к рабочему столу",
    "targets":"Проверить выбор цели, уточнения и распознавание без вызова приложений",
    "latency":"Измерить локальную задержку текста и готовой расшифровки без микрофона",
    "test":"Проверить контракты B и повторить регрессию A в новых профилях",
    "evaluate":"Сравнить NLU на трёх открытых разбиениях",
    "i01":"I01 · Сравнить разбор и подсказки на парах текста без обучения и исполнения",
    "frames":"I01 · Сравнить структурные гипотезы в изолированных языковых процессах",
    "frames-v2":"I01 · Сравнить образование гипотез v1 и v2 на открытых парах или получить слепой разбор v2",
    "frames-v3":"I01 · Сопоставить локальные связи v2 и v3 или получить слепой разбор v3",
    "frames-transfer":"I01 · Перенос на SEARCH_WEB без действий, сравнение с NLU и повтор v3",
    "frames-transfer-v2":"I01 · Проверить границы свободного текста в сравнении с Transfer или получить слепой разбор v2",
    "clock":"Проверить два реальных срока в новом профиле без озвучивания",
    "shell":"Проверить окно без NLU и отказы проверки пакета",
    "history":"Сверить точки возврата и объекты Git",
    "build":"Собрать и подписать автономный тестовый ZIP новым тестовым ключом",
    "verify":"Сверить подпись, ZIP и все файлы по внешнему отпечатку",
    "contents":"Сверить встроенные модули активного EXE с кодом проекта без запуска",
    "slots":"Показать указатели активного и предыдущего слотов без проверки содержимого",
    "retire":"Удалить только сверенную распаковку вне активной и резервной версий",
    "rollback":"Проверить и вернуть предыдущий слот без изменения профиля",
    "disputes":"Проверить сбои таймера и сверку напоминаний, включая профиль двух прежних EXE",
    "replay":"R01 · Повтор после обрыва на новых профилях, с подменой устройств, без EXE и слотов",
    "continuity":"Сверить сохранность одного синтетического профиля при смене версий EXE и откате",
    "recovery":"Проверить аварийное переключение build48 и build49 на временном стенде",
    "restore":"Установить проверенный ZIP в новый лабораторный слот",
    "probe":"Проверить восстановленный EXE с отключёнными физическими действиями",
    "cycle":"Проверить перезапуск и выход EXE на изолированном профиле",
    "launch":"Запустить проверенный EXE из активного слота",
    "publish":"Проверить требования публикации. Внешняя отправка заблокирована",
    "evidence":"Пересчитать опубликованную ведомость и результаты",
}


def run(argv):
    result = subprocess.run([str(x) for x in argv],cwd=ROOT)
    if result.returncode:
        raise SystemExit(f"Операция завершилась с кодом {result.returncode}.")


def need(ok,message):
    if not ok:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(prog="sv",description="SkynetVS · управление стендом")
    parser.add_argument("--stand",type=Path,default=DEFAULT,help="Корень на D:/SkynetVS-Lab")
    parser.add_argument("--python",type=Path,default=PYTHON,help="CPython 3.12 x64 со стендовыми зависимостями")
    sub = parser.add_subparsers(dest="cmd",required=True)
    for name,description in COMMANDS.items():
        p = sub.add_parser(name,help=description,description=description)
        if name in ("cognitive-v4-teach","cognitive-v4-review","cognitive-v2-teach","cognitive-v2-review","cognitive-v3-teach","cognitive-v3-review"):
            p.add_argument("--teacher" if name.endswith("teach") else "--review",type=Path,required=True)
            p.add_argument("--sha256",required=True)
            if name.endswith("review"):
                p.add_argument("--sessions",type=Path,required=True)
                p.add_argument("--sessions-sha256",required=True)
        if name=="cognitive-v4-reference":
            p.add_argument("--reference",type=Path,required=True)
            p.add_argument("--sha256",required=True)
            p.add_argument("--predictions",type=Path,required=True)
            p.add_argument("--predictions-sha256",required=True)
        if name in ("experience","diagnose"):
            p.add_argument("--reminder-text",action="store_true",
                           help="Только изолированные проверки напоминаний без устройств и распознавания")
        if name in ("start","launch"):
            p.add_argument("--profile",default="desk-b",help="Имя с префиксом desk-")
            p.add_argument("--no-classifier",action="store_true")
            p.add_argument("--ui",choices=["classic","modern"],default=None,help="Выбор интерфейса (classic или modern)")
        if name in ("build","restore","probe","verify","launch","cycle","rollback","contents","retire","packaged-apps"):
            p.add_argument("folder",help="Имя каталога сборки внутри стенда")
        if name=="migrate":
            p.add_argument("copy",help="Имя папки с копией внутри imports стенда")
        if name=="speech":
            p.add_argument("--source",type=Path,default=ROOT/"models/model_large",help="Папка Vosk ru-0.42")
        if name in ("frames","frames-v2","frames-v3","frames-transfer","frames-transfer-v2"):
            p.add_argument("--no-classifier",action="store_true",help="Только режим без весов")
        if name in ("i01","frames","frames-v2","frames-v3","frames-transfer","frames-transfer-v2"):
            p.add_argument("--input",type=Path,help="JSON рецензента внутри стенда, по умолчанию открытая демонстрация")
            p.add_argument("--sha256",help="Заранее закреплённый SHA-256 внешнего JSON")
        if name in ("passage","i01","frames","frames-v2","frames-v3","frames-transfer","frames-transfer-v2"):
            p.add_argument("--assets",type=Path,default=DEFAULT/"assets",help="Каталог с проверенным классификатором стенда")
        if name=="retire":
            p.add_argument("--slot",required=True,help="Имя неактивного слота из slots")
            p.add_argument("--revision",required=True,help="Полный Git SHA опубликованной описи")
        if name=="rollback":
            p.add_argument("--from-slot",required=True,help="Текущий активный слот по выводу slots")
        if name in ("probe","launch","cycle"):
            p.add_argument("--revision",default="current",help="Полный Git SHA исходников для сверки старого EXE")
        if name in ("verify","restore","probe","launch","cycle","rollback","contents","retire","packaged-apps"):
            p.add_argument("--pin",required=True,help="SHA-256 внешнего тестового публичного ключа")
        if name=="publish":
            p.add_argument("--channel",choices=["Lab","Preview"],required=True)
            p.add_argument("--version",required=True)
            p.add_argument("--sha256",required=True)
    a = parser.parse_args()
    cmd = a.cmd
    if cmd=="publish":
        need(len(a.sha256)==64 and all(c in "0123456789abcdef" for c in a.sha256),"Требуется SHA-256.")
        raise SystemExit(f"{a.channel} {a.version} {a.sha256}. Нужны независимая приёмка этого пакета и отдельное "
                         "согласие владельца на версию, канал и SHA-256. Внешних операций нет.")
    need(os.name=="nt" and LAB.is_dir() and LAB.resolve()==LAB,"Требуется Windows и доступный D:/SkynetVS-Lab.")
    d = a.stand.absolute()
    need(d.resolve()==d and LAB in d.parents and ".." not in d.parts,"Недопустимый каталог стенда.")
    if hasattr(a,"folder"):
        import re
        need(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}",a.folder),"Некорректное имя сборки.")
        work = d/a.folder
        need(work.resolve()==work,"Переадресованный каталог.")
    need(a.python.is_file(),"Не найден Python 3.12. Укажите --python перед командой.")
    for name in ("tmp","local","cache"):
        folder = d/name
        need(folder.resolve()==folder,"Ссылка в пути стенда.")
        folder.mkdir(parents=True,exist_ok=True)
    for key in ("TEMP","TMP","TMPDIR","LOCALAPPDATA","APPDATA","USERPROFILE","HOME",
                "PIP_CACHE_DIR","XDG_CACHE_HOME","PYINSTALLER_CONFIG_DIR"):
        os.environ[key] = str(d/("tmp" if key in ("TEMP","TMP","TMPDIR") else
                                   "cache" if "CACHE" in key or "CONFIG_DIR" in key else "local"))
    os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(d/"isolated")
    py = [a.python,"-I","-B","-X","utf8"]
    uid = uuid.uuid4().hex[:12]
    if getattr(a,"reminder_text",False):
        run(py+["verification/i06/regression.py",cmd,d])
        return
    required = []
    runtime = ["PySide6","psutil","pycaw","comtypes","sounddevice","winrt.windows.media.control","vosk"]
    if cmd in ("doctor","start","migrate","migration","continuity","disputes","build","diagnose","test","clock","shell","experience","cadence","interruptions","alternatives","repair","dictation","acoustics","speech","targets","apps","forms","levels","packaged-apps","latency","playback","snapshots","recycle","finalize"):
        required.extend(runtime+["edge_tts"])
    if cmd=="acoustics":
        required.append("numpy")
    if cmd=="replay":
        required.extend(["PySide6","psutil","pycaw","comtypes"])
    if cmd=="close-guard":
        required.extend(["comtypes","nacl"])
    if cmd in ("voice-cycle","passage"):
        required.extend(["PySide6","comtypes","pycaw","nacl"])
    if cmd in ("train","doctor","evaluate"):
        required.extend(["sklearn","joblib"])
    if cmd in ("doctor","build","verify","probe","restore","launch","evidence","shell","cycle","rollback","slots","recovery","continuity","disputes","contents","packaged-apps"):
        required.append("nacl")
    if cmd=="retire":
        required.extend(["nacl","psutil"])
    if cmd in ("doctor","build","contents"):
        required.append("PyInstaller")
    run(py+["-c",CHECK,str(d/"deps"),*required])
    if cmd=="doctor":
        print("Python",a.python,"Стенд",d,"Свободно ГиБ",shutil.disk_usage(d).free//1024**3)
        for f in ("assets","audio","deps","active"):
            print(f,(d/f).exists())
        return
    if cmd in ("inventory","train","models"):
        run(py+["ops/vault.py","verify" if cmd=="models" else cmd])
    elif cmd in ("prepare","large"):
        run(py+["ops/prepare.py",d/"assets"]+(["large"] if cmd=="large" else []))
    elif cmd=="cognitive-v4-read":
        run(py+["-S","verification/cl4_read_trials.py",d,uid])
    elif cmd=="cognitive-v4-dialogue":
        run(py+["-S","verification/cl4_dialogue_trials.py",d,uid])
    elif cmd=="cognitive-v4-transfer":
        run(py+["-S","verification/cl4_transfer.py",d,uid])
    elif cmd=="cognitive-v4-teach":
        run(py+["-S","verification/cl4_blind.py",d,uid,"teach",a.teacher,a.sha256])
    elif cmd=="cognitive-v4-review":
        run(py+["-S","verification/cl4_blind.py",d,uid,"review",a.review,a.sha256,a.sessions,a.sessions_sha256])
    elif cmd=="cognitive-v4-reference":
        run(py+["-S","verification/cl4_blind.py",d,uid,"reference",a.reference,a.sha256,
                a.predictions,a.predictions_sha256])
    elif cmd=="cognitive-v4-blind":
        run(py+["-S","verification/cl4_blind_trials.py",d,uid])
    elif cmd=="cognitive-v3-teach":
        run(py+["-S","verification/cl3_blind.py",d,uid,"teach",a.teacher,a.sha256])
    elif cmd=="cognitive-v3-review":
        run(py+["-S","verification/cl3_blind.py",d,uid,"review",a.review,a.sha256,a.sessions,a.sessions_sha256])
    elif cmd=="cognitive-v2-teach":
        run(py+["-S","verification/cl2_blind.py",d,uid,"teach",a.teacher,a.sha256])
    elif cmd=="cognitive-v2-review":
        run(py+["-S","verification/cl2_blind.py",d,uid,"review",a.review,a.sha256,a.sessions,a.sessions_sha256])
    elif cmd=="cognitive-v2-dialogue":
        run(py+["-S","verification/cl2_dialogue_trials.py",d,uid])
    elif cmd=="cognitive-v2-induction":
        run(py+["-S","verification/cl2_induction.py",d,uid])
    elif cmd=="cognitive-v2-lifecycle":
        run(py+["-S","verification/cl2_lifecycle.py",d,uid])
    elif cmd=="cognitive-v3-space":
        run(py+["-S","verification/cl3_space_trials.py",d,uid])
    elif cmd=="cognitive-v3-transfer":
        run(py+["-S","verification/cl3_trials.py",d,uid])
    elif cmd=="cognitive-v3-revision":
        run(py+["-S","verification/cl3_revision_trials.py",d,uid])
    elif cmd=="cognitive-v3-blind":
        run(py+["-S","verification/cl3_blind_trials.py",d,uid])
    elif cmd=="cognitive":
        run(py+["-S","verification/cognitive_trials.py",d,uid])
    elif cmd=="cognitive-reason":
        run(py+["-S","verification/cognitive_reason_trials.py",d,uid])
    elif cmd=="cognitive-lessons":
        run(py+["-S","verification/cognitive_lesson_trials.py",d,uid])
    elif cmd=="replay":
        run(py+["verification/replay.py",d,uid])
    elif cmd=="close-guard":
        run(py+["verification/close_guard.py",d,uid])
    elif cmd=="voice-cycle":
        run(py+["verification/voice_cycle.py",d,uid])
    elif cmd in ("frames","frames-v2","frames-v3","frames-transfer","frames-transfer-v2"):
        need((a.input is None)==(a.sha256 is None),"Для внешнего материала нужны --input и --sha256 вместе.")
        driver = {"frames":"verification/frame_trials.py","frames-v2":"verification/frame_comparison.py",
                  "frames-v3":"verification/frame_scopes.py","frames-transfer":"verification/frame_transfer_trials.py",
                  "frames-transfer-v2":"verification/frame_boundary_trials.py"}[cmd]
        run(py+["-S",driver,d,uid,"off" if a.no_classifier else a.assets.absolute()]+
            ([a.input.absolute(),a.sha256] if a.input else []))
    elif cmd=="i01":
        need((a.input is None)==(a.sha256 is None),"Для внешнего материала нужны --input и --sha256 вместе.")
        run(py+["-S","verification/i01.py",d,uid,a.assets.absolute()]+
            ([a.input.absolute(),a.sha256] if a.input else []))
    elif cmd=="passage":
        run(py+["verification/passage.py",d,uid,a.assets.absolute()])
    elif cmd=="media":
        run(py+["ops/media.py",d])
    elif cmd in ("audio","dialogue"):
        run(["pwsh","-NoProfile","-File","verification/voices.ps1",d/cmd]+(["-Dialogue"] if cmd=="dialogue" else []))
    elif cmd in ("alternatives","repair","dictation","acoustics"):
        need((d/"assets").is_dir(),"Выполните prepare.")
        run(py+["-c",BOOT,d/"deps",f"verification/{cmd}.py",d,uid])
    elif cmd in ("cadence","interruptions"):
        inputs = (1,3,5,7,8,9) if cmd=="cadence" else (2,3,7,8)
        need(all((d/"dialogue"/f"{i}.wav").is_file() for i in inputs),"Выполните dialogue.")
        run(py+["-c",BOOT,d/"deps",f"verification/{cmd}.py",d,uid])
    elif cmd=="speech":
        need((d/"audio/0.wav").exists(),"Выполните audio.")
        run(py+["-c",BOOT,d/"deps","verification/speech.py",d,uid,a.source.absolute()])
    elif cmd in ("snapshots","recycle"):
        need((d/"assets").is_dir(),"Выполните prepare.")
        script = "snapshot_trials" if cmd=="snapshots" else "recycle_trials"
        run(py+["-c",BOOT,d/"deps",f"verification/{script}.py",d,uid])
    elif cmd=="finalize":
        need((d/"generated-media/tone.m4a").is_file(),"Выполните media.")
        run(py+["-c",BOOT,d/"deps","verification/finalization.py",d,uid])
    elif cmd=="playback":
        run(py+["-c",BOOT,d/"deps","verification/music_trials.py",d,uid])
    elif cmd in ("levels","forms"):
        need((d/"assets").is_dir(),"Выполните prepare.")
        script = "legacy_forms" if cmd=="forms" else "volume_trials"
        run(py+["-c",BOOT,d/"deps",f"verification/{script}.py",d])
    elif cmd=="packaged-apps":
        run(py+["verification/packaged_apps.py",d,work,a.pin])
    elif cmd=="apps":
        run(py+["-c",BOOT,d/"deps","verification/application_trials.py",d,uid])
    elif cmd=="targets":
        run(py+["-c",BOOT,d/"deps","verification/target_trials.py",d,uid])
    elif cmd=="experience":
        run(py+["-c",BOOT,d/"deps","verification/experience.py",d,uid])
    elif cmd=="migration":
        need((d/"assets").is_dir(),"Выполните prepare.")
        run(py+["-c",BOOT,d/"deps","verification/migration.py",d,uid])
    elif cmd=="migrate":
        need((d/"assets").is_dir(),"Выполните prepare.")
        run(py+["-c",BOOT,d/"deps","src/skynet/main.py","--assets",d/"assets","--import-copy",a.copy])
    elif cmd in ("start","diagnose"):
        need((d/"assets").is_dir(),"Выполните prepare.")
        args = ["--assets",d/"assets"]
        if cmd=="diagnose":
            need((d/"audio/0.wav").exists(),"Выполните audio.")
            args.extend(["--probe",d,"--profile","desk-"+uid])
        else:
            args.extend(["--profile",a.profile])
            if a.no_classifier:
                args.append("--no-classifier")
            if a.ui:
                args.extend(["--ui",a.ui])
        run(py+["-c",BOOT,d/"deps","src/skynet/main.py",*args])
        if cmd=="diagnose":
            print(d/("desk-"+uid+".json"))
    elif cmd=="retire":
        run(py+["ops/package.py",cmd,d,work,a.pin,a.slot,a.revision])
    elif cmd=="slots":
        run(py+["ops/package.py",cmd,d])
    elif cmd in ("continuity","disputes"):
        run(py+["-c",BOOT,d/"deps","verification/continuity.py",d,uid]+(["--review"] if cmd=="disputes" else []))
    elif cmd=="recovery":
        run(py+["verification/recovery.py",d,uid])
    elif cmd in ("build","verify","restore","probe","launch","cycle","rollback","contents"):
        run(py+["ops/package.py",cmd,d,work]+([] if cmd=="build" else [a.pin])+
            ([a.from_slot] if cmd=="rollback" else [a.revision] if hasattr(a,"revision") else [])+
            (["--profile",a.profile]+(["--no-classifier"] if a.no_classifier else [])
             +(["--ui",a.ui] if a.ui else []) if cmd=="launch" else []))
    elif cmd=="evaluate":
        run(py+["verification/evaluate.py",d,"grouped-"+uid+".json.gz"])
        print(d/("grouped-"+uid+".json.gz"))
    elif cmd=="latency":
        run(py+["-c",BOOT,d/"deps","verification/latency.py",d,uid])
    elif cmd=="clock":
        run(py+["-c",BOOT,d/"deps","verification/contracts.py",d,uid,"--clock"])
    elif cmd=="shell":
        run(py+["-c",BOOT,d/"deps","verification/shell.py",d,uid])
    elif cmd=="history":
        run(py+["-S","ops/history.py"])
    elif cmd=="test":
        run(py+["-c",BOOT,d/"deps","verification/contracts.py",d,uid])
        run(py+["-S","verification/runtime.py",d/("legacy-"+uid)])
    elif cmd=="evidence":
        run(py+["verification/audit.py"])


CHECK = """
import sys,importlib.util
if sys.version_info[:2]!=(3,12) or sys.maxsize<2**32: raise SystemExit('Нужен CPython 3.12 x64')
sys.path.insert(0,sys.argv[1])
for name in sys.argv[2:]:
    try: ok=importlib.util.find_spec(name)
    except ImportError: ok=False
    if not ok: raise SystemExit('Отсутствует '+name+'. См. ops/requirements.txt')
"""
BOOT = """
import runpy,sys
sys.path.insert(0,sys.argv.pop(1))
sys.argv.pop(0)
runpy.run_path(sys.argv[0],run_name='__main__')
"""

if __name__=="__main__":
    main()
