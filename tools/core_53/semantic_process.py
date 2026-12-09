"""Isolated stdin/stdout protocol. Only trusted language imports precede the I/O seal."""
import ast
import json
from pathlib import Path
import sys
from types import ModuleType

sys.path.insert(0,str(Path(__file__).resolve().parent))
# The historical Ledger module also imports evaluation tools and snapshot readers.
# Load just its frozen class definition in this child, before accepting any input.
ledger_file = Path(__file__).resolve().parents[1] / "skynet_concept_acquisition.py"
tree = ast.parse(ledger_file.read_text(encoding="utf-8"))
ledger_class, = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name=="Ledger"]
ledger_module = ModuleType("skynet_concept_acquisition")
exec(compile(ast.Module(body=[ledger_class], type_ignores=[]), str(ledger_file), "exec"), ledger_module.__dict__)
sys.modules[ledger_module.__name__] = ledger_module
from reader import interpret


def seal(event, args):
    if (event == "open" or event.startswith(("os.", "socket.", "subprocess.", "ctypes.",
                                             "winreg.", "shutil.", "glob.", "pathlib."))):
        raise PermissionError("semantic worker cannot access external state: " + event)


def main():
    sys.addaudithook(seal)
    payload = json.loads(sys.stdin.buffer.read())
    if set(payload) != {"question","events","reply"}:
        raise ValueError("language-only protocol")
    result = interpret(**payload)
    if payload["reply"] is not None and "clarification" not in result and "reply_error" not in result:
        result = dict(state="unparsed",reason="unsolicited_clarification",prior_reading=result,candidates=[])
    result.update(question=payload["question"], reply=payload["reply"])
    sys.stdout.buffer.write(json.dumps(result,sort_keys=True,ensure_ascii=False).encode())


if __name__ == "__main__":
    main()
