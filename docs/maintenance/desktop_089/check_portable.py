"""Check the deliverable's embedded worker without host Python, Git or a research checkout."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("app", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
rt = args.app.resolve() / "_internal/cognitive"
archive = Path(__file__).resolve().parents[1] / "cognitive_lab_chat_01/ui-cli.json.gz"
cases = json.loads(gzip.decompress(archive.read_bytes()))["cases"]
rows = {}
for name, case in cases.items():
    with tempfile.TemporaryDirectory() as work:
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR")}
        env.update(PATH="", TMP=work, TEMP=work, TMPDIR=work)
        history = case["history"]
        payload = dict(question=history["question"], reply=history["reply"])
        p = subprocess.run([rt/"py/python.exe", "-I", "-S", "-B", "-X", "utf8", rt/"worker.py"],
                           input=json.dumps(payload, ensure_ascii=False).encode(), cwd=work,
                           capture_output=True, timeout=30, env=env, check=True)
        digest = hashlib.sha256(p.stdout).hexdigest()
        assert not p.stderr and digest == case["cli_stdout_sha256"]
        assert json.loads(p.stdout) == case["diagnostic"]
        rows[name] = dict(state=history["state"], stdout_sha256=digest)
args.output.write_text(json.dumps(rows, indent=2), "utf8")
