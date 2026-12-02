"""Read the deployed project's Lab offer in the installed client without injecting events."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_installed import Run, DELIVERY, EXE, digest, status

if __name__ == "__main__":
    assert digest(EXE) == DELIVERY["lab_exe_sha256"]
    before = status()
    run = Run(dict(SKYNETVS_DIAGNOSTIC_SYNC="0"))
    try:
        run.window.child_window(title="Проверить обновления", control_type="Button").invoke()
        label = run.window.child_window(title_re=r"Доступна версия 0\.6\.3.*", control_type="Text")
        label.wait("visible", timeout=20)
        text = label.window_text()
        # Stop exactly this disposable instance through its manager's worker link.
        args = run.worker.cmdline()
        link = Path(args[args.index("--desktop-worker") + 1]).resolve(strict=True)
        store = (Path(os.environ["LOCALAPPDATA"]) / "SkynetVS-Packages/lab").resolve(strict=True)
        assert link.parent.parent == store and link.name.startswith("run-")
        assert run.worker.ppid() == run.process.pid and Path(args[args.index("--profile") + 1]) == run.profile
        (link / "stop").touch(exist_ok=False)
        assert run.process.wait(10) == 0
    finally:
        run.cleanup()
    after = status()
    assert before == after
    Path(sys.argv[1]).write_text(json.dumps(dict(installed_exe_sha256=digest(EXE),
        ui=text, counts_before=before, counts_after=after), ensure_ascii=False, indent=2) + "\n","utf8")
