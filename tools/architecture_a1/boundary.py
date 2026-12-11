"""Process-wide guard for a single deterministic A1 replay worker."""
import hashlib
import io
import os
import socket
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
ZIP_HASH = "8659daefff1c6e74e1969688bc50adc8920cbcccbb016a4e81dd3cb64e3d4d93"
MODEL_HASH = "4f02349ec86c5095494984c423aa89889a32334039c185f43972af04f9dc8f9e"
DENY = {
    "os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.startfile", "os.link",
    "os.symlink", "os.truncate", "os.chmod", "os.system", "os.exec", "os.spawn",
    "subprocess.Popen", "sqlite3.connect", "webbrowser.open", "os.kill",
    "winreg.CreateKey", "winreg.SetValue", "winreg.DeleteKey", "winreg.DeleteValue",
}
WRITE = os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_APPEND


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Guard:
    def __init__(self):
        self.denied = []

    def audit(self, event, args):
        writing = event == "open" and args[2] & WRITE
        if writing or event in DENY or event.startswith("socket."):
            self.denied.append(event)
            raise PermissionError(event)

    def controls(self):
        # Synthetic audit events never touch the respective operating system API.
        for event, args in [("open", ("sample", "w", os.O_CREAT)),
                            ("os.rename", ()), ("subprocess.Popen", ()),
                            ("socket.connect", ()), ("sqlite3.connect", ()),
                            ("os.startfile", ())]:
            try:
                sys.audit(event, *args)
            except PermissionError:
                require(self.denied[-1] == event, event)
            else:
                raise RuntimeError(event)
        controls = self.denied[:]
        self.denied.clear()
        return controls


def isolate():
    require(sys.flags.isolated and sys.dont_write_bytecode, "run Python with -I -B")
    require(Path.cwd().resolve() == ROOT, "run from isolated export")
    require(ROOT.is_relative_to(Path("D:/SkynetVS-Lab").resolve()), "lab export required")
    profile = ROOT.parent / "empty-profile"
    require(not profile.exists() and not profile.is_symlink(), "profile must be absent")
    for key in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME", "SKYNETVS_DESKTOP_PROFILE"):
        os.environ[key] = str(profile)
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(ROOT.parent / "tmp")
    os.environ.update(NLU_ACCEPT_CONF="0.35", NLU_SAY_CONF="0.55",
                      PYTHON_DOTENV_DISABLED="1", HOTWORDS="скайнет,skynet")
    socket.gethostname = lambda: "a1-offline"
    guard = Guard()
    sys.addaudithook(guard.audit)
    return profile, guard


def load_model(archive):
    # Load only the pinned release bytes, never a user-provided joblib stream.
    with archive.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == ZIP_HASH, "ZIP")
        stream.seek(0)
        with zipfile.ZipFile(stream) as package:
            name, = [n for n in package.namelist() if n.endswith("/nlu_intent.joblib")]
            data = package.read(name)
    require(hashlib.sha256(data).hexdigest() == MODEL_HASH, "model")
    import joblib
    return joblib.load(io.BytesIO(data))
