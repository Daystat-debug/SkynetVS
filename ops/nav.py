"""Find the owning files in this checkout, including local changes. No app imports."""
import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
topics = {
    "session": ("host interface profile","runtime","сесс подтвержд отмен допуск профил сбо блокиров"),
    "actions": ("workspace effects kernel/action_broker","runtime scenarios","навык окн громк напомин диктов музык"),
    "timer": ("clockwork kernel/coordinator kernel/journal kernel/timer","runtime","таймер срок"),
    "knowledge": ("knowledge memory","runtime","привязк памят урок знани обучен отзыв"),
    "language": ("intents kernel/language","runtime","понимани язы команд nlu"),
    "audio": ("voice interface","release runtime","реч микрофон аудио голос"),
    "desktop": ("main window","release","интерфейс сборк обновлен установк откат"),
}
query = " ".join(sys.argv[1:]).lower()
for key,(src,tests,hints) in topics.items():
    if not query or key in query or any(s in query for s in hints.split()):
        print(key,"docs/foundation/architecture.md")
        print(*(f"src/skynet/{n}.py" for n in src.split()))
        print(*(f"verification/{n}.py" for n in tests.split()))
        if key in ("audio","desktop"):
            print("ops/client.py ops/package.py ops/speech.py")
if query:
    for folder in ("src","ops","verification"):
        for path in sorted((ROOT/folder).rglob("*.py")):
            for n in ast.walk(ast.parse(path.read_bytes())):
                if isinstance(n,(ast.ClassDef,ast.FunctionDef)) and n.name.lower()==query:
                    print(path.relative_to(ROOT),n.lineno,n.name)
