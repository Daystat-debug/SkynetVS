"""Exercise the ordinary main loop in an archive of the candidate, with text at the STT boundary."""
import json
from pathlib import Path
import runpy
import sys
import time

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
from modules.stt_vosk import VoskSTT
from modules.tts_edge import EdgeTTS


def fixture_phrase(self):
    while not (root / "present").exists():
        time.sleep(0.01)
    count = 0
    for name, module in sys.modules.copy().items():
        if name.startswith("modules.") and getattr(module, "__file__", None):
            Path(module.__file__).resolve().relative_to(root)
            count += 1
    (root / "module-origins.json").write_text(json.dumps({"verified": True, "count": count}))
    yield "скайнет напомни через 20 минут проверить доставку"


VoskSTT.listen_phrases = fixture_phrase
EdgeTTS.speak_blocking = lambda self, text: None
EdgeTTS.speak_interruptible = lambda self, text: None
runpy.run_path(str(root / "main.py"), run_name="__main__")
