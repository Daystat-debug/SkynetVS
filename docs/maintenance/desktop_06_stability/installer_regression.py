"""Replay the accepted MSI tests with only artifact versions and receipt directory changed."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "desktop_06"
sys.path.insert(0, str(PREVIOUS))
SCRIPTS = {
    "lab": ("verify_installer.py", "fdae0b0cef8cc8ee0309a6d2d1d296b6004d9e66c65f3d1742f3e55566bcee04", "run"),
    "preview": ("verify_preview.py", "58f23b7edbcd4adca7abead599dc240785bf9cde1956e5a4b83f36f1610518c5", "check"),
}

if __name__ == "__main__":
    lane, *paths = sys.argv[1:]
    file, expected, entry = SCRIPTS[lane]
    source = PREVIOUS / file
    raw = source.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Unexpected historical test source")
    code = raw.decode("utf8").replace("0.6.0", "0.6.2").replace("0.6.1", "0.6.3")
    code = code.replace(r"0\.6\.1", r"0\.6\.3")
    scope = dict(__file__=str(source), __name__="stability_regression")
    exec(compile(code, str(source), "exec"), scope)
    scope["HERE"] = HERE
    *args, output = [Path(p).resolve() for p in paths]
    output.write_text(json.dumps(scope[entry](*args), ensure_ascii=False, indent=2) + "\n", "utf8")
