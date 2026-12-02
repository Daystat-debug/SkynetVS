"""Run from the restored Lab tree. No calls to a live provider or a real user profile."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))

from modules.desktop_slots import Slots
from modules.desktop_updates import Refused, verify
from modules.desktop_speech import PhaseFailed, SpeechSupervisor, SpeechCancelled
from modules.tts_edge import EdgeTTS


class ManagedSpeech(unittest.TestCase):
    def test_expired_operation_reaps_child(self):
        events = []
        guard = SpeechSupervisor(threading.Event(), lambda kind, **fields: events.append(fields))
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"]) as child:
            with self.assertRaises(PhaseFailed):
                guard.wait(child, "test", 0.1)
            self.assertIsNotNone(child.poll())
        self.assertEqual(events[-1]["outcome"], "timeout")

    def test_stop_before_synthesis_never_spawns_or_retries(self):
        stopped = threading.Event()
        stopped.set()
        tts = EdgeTTS()
        tts.manage_desktop_speech(stopped)
        tts.desktop_speech_event = lambda *args: None
        with patch("subprocess.Popen") as spawn, patch.object(tts, "_speak_locally") as fallback:
            with self.assertRaises(SpeechCancelled):
                tts.speak_blocking("Лабораторная проверка.")
            spawn.assert_not_called()
            fallback.assert_not_called()

    def test_signed_older_slot_cannot_hide_repaired_base(self):
        previous = Path(__file__).resolve().parents[1] / "desktop_06" / "feeds" / "lab.json"
        raw = previous.read_bytes()
        release = verify(raw, "lab", installed=True)
        self.assertEqual(release.version, "0.6.1")
        with tempfile.TemporaryDirectory() as name, patch.dict(os.environ, {"LOCALAPPDATA": name}):
            root = Path(name)
            slots = Slots(root / "program" / "base.exe", root / "profile", "lab")
            slot = slots.root / release.digest[:20]
            slot.mkdir()
            (slot / "release.json").write_bytes(raw)
            with self.assertRaisesRegex(Refused, "Базовый установщик"):
                slots.resolve(release.digest)
            self.assertEqual(slots.resolve("base")[1], "0.6.2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
