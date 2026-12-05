"""Run with the build interpreter from the restored source tree (and release models)."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch


def check(tmp):
    source = Path.cwd()
    sys.path.insert(0, str(source))
    os.environ.update(SKYNETVS_DESKTOP_PROFILE=str(tmp), HOTWORDS="скайнет",
                      IGNORE_AFTER_TTS_SEC="0", ACK_IGNORE_SEC="0")
    from main import main
    from modules.actions import Actions
    from modules.tts_edge import EdgeTTS, TTSPlaybackError
    from tools.test_desktop_spoken_commands import no_audio

    with patch.object(EdgeTTS, "_run_synthesis", side_effect=no_audio), \
         patch.object(EdgeTTS, "_speak_locally", side_effect=TTSPlaybackError("simulated device failure")), \
         patch.object(Actions, "_open_app") as launch, redirect_stdout(io.StringIO()):
        main(probe_phrases=("скайнет привет", "скайнет открой блокнот",
                            "скайнет напомни через двадцать минут проверить звук"))
    launch.assert_called_once_with("notepad")
    records = [json.loads(row) for row in (tmp/"data/logs/runtime.jsonl").read_bytes().splitlines()]
    decisions = [r["final_meta"]["intent"] for r in records if r["kind"] == "stt_diagnostic"]
    assert decisions == ["GREET", "OPEN_APP", "CREATE_REMINDER"], decisions
    speech = [r for r in records if r["kind"] == "phrase_speech_failed"]
    assert len(speech) == 1 and not speech[0]["retry_queued"]
    returned = [r for r in records if r["kind"] == "command_reply_failed_after_execution"]
    assert [r["intent"] for r in returned] == ["OPEN_APP", "CREATE_REMINDER"]
    assert all(r["action_returned"] and not r["retry_queued"] for r in returned)
    reminders = json.loads((tmp/"data/reminders.json").read_bytes())["reminders"]
    assert len(reminders) == 1 and reminders[0]["text"] == "проверить звук"
    assert len({r["session_id"] for r in records if "session_id" in r}) == 1
    return dict(injected=["Edge NoAudioReceived", "SAPI playback failure"], command_intents=decisions,
                recoverable_phrase_failures=len(speech), after_action_voice_failures=len(returned),
                observed_dispatch_calls=launch.call_count, reminders_persisted=1, application_returned=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as profile:
        print(json.dumps(check(Path(profile)), indent=2))
