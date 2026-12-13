"""Find the owning files in this checkout, including local changes. No app imports."""
import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
topics = {
    "migration": ("transfer chat host profile workspace effects desk main","migration audit","импорт перенести перенос миграц копи профиль"),
    "session": ("host interface profile","runtime","сесс подтвержд отмен допуск профил сбо блокиров"),
    "dictation": ("voice language desk interface host native win32","dictation dictation_live acoustics form_trials editor_live editor_external audit","акустик acoustics диктовк дикту ввод правка текст поле поля перенос табуляци review_field richedit edit press_backspace press_tab press_enter"),
    "closing": ("background native win32 applications host desk responses","application_trials packaged_apps private_desktop window_wait audit","закрытие закрыти закрой закрыть close_active_window close_app wm_close"),
    "launch": ("background applications desk native host responses","application_trials packaged_apps private_desktop launch_wait experience revision_trials target_trials audit","запуск запуске открыть диспетчер open_app open_task_manager"),
    "focus": ("win32 native voice host responses background desk","application_trials window_wait focus_live foreground_live audit","active_window_info активное фокус переднем"),
    "console": ("win32 native desk responses","console_trials experience audit","lock_screen блокировк заблокируй wts консоли"),
    "recycle": ("recycle native win32 desk responses main","recycle_trials experience shell audit","корзин очисти мусор recycle pidl удалени"),
    "snapshot": ("snapshots win32 native language dialogue desk responses main","snapshot_trials experience audit","снимок снимк скриншот screenshot диспле монитор png"),
    "playback": ("music native host desk responses","music_trials player_wait personal silent_live media_live audit","музык медиасес плеер перемотк трек"),
    "forms": ("language intents host desk voice native temporal","legacy_forms form_trials interruptions audit","точные команды 0.8.9 остановись дежурств forms short_stop ввод энтер"),
    "routes": ("output native desk host voice main","routes_live output_trials audit","наушник колонк аудиовыход переключи звук назначени"),
    "volume": ("native output win32 host language voice responses","volume_trials output_trials audit","громк тише громче выключи звук включи звук volume mute unmute"),
    "actions": ("native applications services recording win32 output workspace effects kernel/action_broker","contracts dispute_cases experience addresses address_live output_trials application_trials packaged_apps private_desktop recording_trials finalization capture_trials copy_trials runtime simulator editor_live loopback_live screen_live","навык прилож программ окн аудиовыход наушник колонк звук громк ip айпи адрес напомин диктов музык запис экспорт копир"),
    "timer": ("clockwork civil temporal inbox effects dialogue workspace host kernel/coordinator kernel/journal kernel/timer","runtime experience overlap receipts agenda revision_trials","таймер срок напомин"),
    "knowledge": ("knowledge memory examples teaching host voice desk main","runtime experience personal example_trials shell","привязк памят урок знани обучен отзыв фраз приветств пример"),
    "language": ("intents language search targets dialogue classifier assets kernel/language","contracts evaluate experience target_trials alternatives agenda scope_trials","поиск понимани язы команд nlu модел"),
    "audio": ("voice sound desk background native winvoice interface responses vosk_pack pack_ui decoder assets","contracts experience runtime latency cadence interruptions listening mic_release_live overlap turns speech alternatives repair revision_trials","исправлен реч микрофон аудио голос vosk распознаван замолчи слушать прервать"),
    "desktop": ("main desk chat inbox","audit recovery continuity dispute_cases receipts","профил интерфейс сборк обновлен установк откат восстановл слот чат"),
}
query = " ".join(sys.argv[1:]).lower()
for key,(src,tests,hints) in topics.items():
    if not query or key in query or any(s in query for s in hints.split()):
        print(key,"docs/desktop/README.md")
        print(*(f"src/skynet/{n}.py" for n in src.split()))
        print(*(f"verification/{n}.py" for n in tests.split()))
        if key in ("audio","desktop","migration"):
            print("sv.py ops/package.py ops/slots.py ops/prepare.py")
        if key=="routes":
            print("docs/desktop/evidence/live/routes-49.json docs/desktop/evidence/experience.json")
        if key=="dictation":
            print("docs/desktop/evidence/acoustics.json")
            print("verification/editor_fixture.cpp docs/desktop/evidence/live/editor-child.json docs/desktop/evidence/live/dictation-49.json docs/desktop/evidence/dictation.json")
        if key=="actions":
            print("src/skynet/media_check.cpp ops/media.py verification/media_fixture.cpp")
        if key=="knowledge":
            print("src/skynet/corpus_keys.json verification/intents.json docs/desktop/models.md")
        if key=="language":
            print("ops/fit.py ops/vault.py docs/desktop/models.md")
if query:
    for folder in ("src","ops","verification"):
        for path in sorted((ROOT/folder).rglob("*.py")):
            for n in ast.walk(ast.parse(path.read_bytes())):
                if isinstance(n,(ast.ClassDef,ast.FunctionDef)) and n.name.lower()==query:
                    print(path.relative_to(ROOT),n.lineno,n.name)
