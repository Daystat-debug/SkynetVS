"""Run with python -m tools.test_desktop_spoken_commands on Windows."""
import unittest
from unittest.mock import Mock, patch

from edge_tts.exceptions import NoAudioReceived
from modules.actions import Actions
from modules.action_error import ActionExecutionError
from modules.command_decision import build_command_decision
from modules.command_outcome import classify_command_outcome
from modules.command_runtime import handle_command_runtime
from modules.tts_edge import EdgeTTS, TTSPlaybackError, TTSSynthesisError


def no_audio(*args):
    try:
        raise NoAudioReceived("no audio")
    except NoAudioReceived as error:
        raise TTSSynthesisError("synthesis failed") from error


class SpokenCommands(unittest.TestCase):
    def setUp(self):
        self.tts = EdgeTTS(ducking_enable=False)
        self.logger = Mock()
        self.router = Mock()
        self.tts.desktop_speech_event = self.logger.event

    def command(self, intent, say):
        meta = dict(intent=intent, slots={"app": "notepad"} if intent == "OPEN_APP" else {},
                    confidence=1.0)
        decision = build_command_decision(meta, accept_conf=0.35)
        return handle_command_runtime(
            raw_text="", final_text="", meta=meta, decision=decision,
            outcome=classify_command_outcome(meta, decision), router=self.router,
            learning_memory=Mock(), logger=self.logger, mode_manager=Mock(),
            stt=None, tts=self.tts, say_func=say, say_interruptible_func=Mock(),
            reply_text_func=lambda m: m["intent"], current_mode_name_func=lambda: "direct",
            cancel_cmd_timer_func=Mock())

    def test_synthesis_failure_then_local_speech(self):
        with patch.object(self.tts, "_run_synthesis", side_effect=no_audio), \
             patch.object(self.tts, "_speak_locally") as local:
            self.tts.speak_blocking("ответ")
        local.assert_called_once_with("ответ")
        events = self.logger.event.call_args_list
        self.assertEqual(events[0].args, ("speech_synthesis_failed", dict(provider="edge", cause="NoAudioReceived")))
        self.assertEqual(events[1].args, ("speech_playback_completed", dict(provider="windows_sapi")))

    def test_failed_playback_is_not_replayed(self):
        with patch.object(self.tts, "_run_synthesis"), patch.object(self.tts, "_speak_locally") as local, \
             patch.object(self.tts, "_play_mp3_blocking_windows", side_effect=TTSPlaybackError("player")):
            with self.assertRaises(TTSPlaybackError):
                self.tts.speak_blocking("ответ")
        local.assert_not_called()

    def test_two_voice_failures_preserve_action_and_next_command(self):
        def speak(stt, tts, phrase):
            self.router.execute.assert_called_once()
            tts.speak_blocking(phrase)
        with patch.object(self.tts, "_run_synthesis", side_effect=no_audio), \
             patch.object(self.tts, "_speak_locally", side_effect=TTSPlaybackError("sapi")):
            first = self.command("OPEN_APP", speak)
        self.assertEqual(first.reason, "executed_reply_failed")
        _, fields = self.logger.event.call_args.args
        self.assertTrue(fields["action_returned"])
        self.assertFalse(fields["retry_queued"])
        self.assertEqual(self.command("LIST_REMINDERS", Mock(return_value=1)).reason, "executed")
        self.assertEqual([call.args[0]["intent"] for call in self.router.execute.call_args_list],
                         ["OPEN_APP", "LIST_REMINDERS"])

    def test_rejected_launch_never_speaks_success(self):
        self.router.execute.side_effect = lambda meta: Actions._open_app(None, "notepad")
        say = Mock(return_value=1)
        with patch("modules.actions.subprocess.Popen", side_effect=FileNotFoundError) as launch:
            result = self.command("OPEN_APP", say)
        self.assertEqual(result.reason, "action_failed")
        launch.assert_called_once()
        say.assert_called_once()
        self.assertEqual(say.call_args.args[2], "Не удалось запустить приложение.")
        with self.assertRaises(ActionExecutionError):
            Actions._open_app(None, "")


if __name__ == "__main__":
    unittest.main()
