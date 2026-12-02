"""Fixture for the normal main loop: substitute the two physical speech ports only."""
from pathlib import Path
import runpy
import time

from modules.stt_vosk import VoskSTT
from modules.tts_edge import EdgeTTS


def fixture_phrase(self):
    while not Path("present").exists():
        time.sleep(0.01)
    yield "скайнет напомни через 20 минут проверить доставку"


VoskSTT.listen_phrases = fixture_phrase
EdgeTTS.speak_blocking = lambda self,text: None
EdgeTTS.speak_interruptible = lambda self,text: None
runpy.run_path("main.py",run_name="__main__")
