import json
from pathlib import Path
import subprocess
import sys

CASES = ("eval_tts_settings","eval_speech_io","test_desktop_spoken_commands","eval_runtime_architecture_audit",
         "eval_stt_lifecycle","eval_stt_diagnostics","eval_stt_health_runtime")


if __name__ == "__main__":
    src, output = map(Path,sys.argv[1:])
    rows = []
    for case in CASES:
        run = subprocess.run([sys.executable,"-X","utf8","-B","-m","tools."+case],cwd=src, capture_output=True)
        rows.append(dict(module=case, code=run.returncode, tail=run.stdout.decode("utf8","replace").splitlines()[-4:],
                         stderr=run.stderr.decode("utf8","replace").splitlines()[-3:]))
    output.write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf8")
    sys.exit(int(any(row["code"] for row in rows)))
