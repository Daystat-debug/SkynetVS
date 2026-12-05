# main.py
from __future__ import annotations

import time
import json
import os
import queue
from functools import partial
import threading
import warnings
from pathlib import Path
from typing import Any, Dict

from colorama import init as colorama_init
from dotenv import load_dotenv
from modules.core.config import PATHS
from modules.stt_vosk import VoskSTT
from modules.tts_edge import EdgeTTS
from modules.speech_io import SpeechOutputError
from modules.nlu import predict, pick_named_response
from modules.audio_control import AudioControl
from modules.audio_output import AudioOutputControl
from modules.desktop.screenshot import ScreenshotService
from modules.actions import Actions
from modules.developer_task_ui_launcher import DeveloperTaskUiLauncher
from modules.router import Router
from modules.core.logger import JsonlLogger, LoggerConfig
from modules.core.config import Settings
from modules.weather_service import WeatherService
from modules.desktop.typing_service import TypingService
from modules.text_normalizer import normalize_command_text
from modules.runtime.mode_manager import ModeManager
from modules.desktop.window_context_service import WindowContextService
from modules.learning.learning_memory import LearningMemory
from modules.runtime_observation_trace import RuntimeObservationTrace
from modules.command_decision import build_command_decision
from modules.dictation_commands import is_dictation_stop_phrase
from modules.reply_builder import build_reply_text
from modules.phrase_event_processor import PhraseEventProcessor
from modules.confirmation_runtime import (
    ConfirmationRuntimeResult,
    handle_pending_confirmation_phrase,
)
from modules.learning.confirmed_voice_learning import ConfirmedVoiceLearning
from modules.learning.voice_learning_confirmation_bridge import VoiceLearningConfirmationBridge
from modules.learning.voice_learning_entry_port import VoiceLearningEntryPort
from modules.learning.voice_learning_labeled_store import ConfirmedLearningOutbox
from modules.command_processor import CommandProcessor
from modules.confirmation import (
    is_confirmation_no,
    is_confirmation_yes,
)
from modules.hotword_utils import (
    has_hotword as hotword_has_hotword,
    is_ack_echo as hotword_is_ack_echo,
    is_only_hotword as hotword_is_only_hotword,
    norm_text,
    should_ignore_during_ack_window as hotword_should_ignore_during_ack_window,
    strip_hotword as hotword_strip_hotword,
)
from modules.command_fragments import (
    looks_incomplete_command,
    merge_phrases,
)
from modules.speech_io import (
    say as speech_say,
    say_interruptible as speech_say_interruptible,
)
from modules.timer_service import (
    TimerFiredEvent,
    TimerService,
)
from modules.timer_action_runtime import compose_timer_action_runtime
from modules.volume_action_runtime import compose_volume_action_runtime
from modules.reminder_repository import ReminderRepository
from modules.reminder_runtime import (
    build_reminder_fired_message,
    build_reminder_fired_queue_event,
)
from modules.reminder_service import (
    ReminderFiredEvent,
    ReminderService,
)
from modules.runtime_service_health_runtime import (
    collect_runtime_service_health,
    publish_runtime_service_health,
)
from modules.runtime_service_health_monitor import (
    RuntimeServiceHealthMonitor,
    publish_runtime_service_health_transition,
)
from modules.runtime.runtime_shutdown import shutdown_runtime_services
from modules.runtime.voice_lifecycle import VoiceLifecycle, schedule_restart_after_exit

colorama_init()
if PATHS.profile is None:
    load_dotenv()
else:
    os.environ["ERROR_LOG_PATH"] = str(PATHS.data / "logs/errors.jsonl")

# подавляем шумные warnings от pycaw (не влияют на работу)
warnings.filterwarnings(
    "ignore",
    message=r"COMError attempting to get property .* from device .*",
    category=UserWarning,
    module=r"pycaw\.utils",
)

SETTINGS = Settings.from_env()

def norm(text: str) -> str:
    return norm_text(text)


def has_hotword(text: str) -> bool:
    return hotword_has_hotword(text, hotwords=SETTINGS.hotwords)


def strip_hotword(text: str) -> str:
    return hotword_strip_hotword(text, hotwords=SETTINGS.hotwords)


def is_only_hotword(text: str) -> bool:
    return hotword_is_only_hotword(text, hotwords=SETTINGS.hotwords)


def is_ack_echo(text: str) -> bool:
    return hotword_is_ack_echo(text, ack_text=SETTINGS.ack_text)


def should_ignore_during_ack_window(text: str) -> bool:
    return hotword_should_ignore_during_ack_window(
        text,
        hotwords=SETTINGS.hotwords,
        ack_text=SETTINGS.ack_text,
    )


def say(stt: VoskSTT, tts: EdgeTTS, text: str, *, mute_stt: bool = True) -> float:
    return speech_say(stt, tts, text, mute_stt=mute_stt)


def say_interruptible(tts: EdgeTTS, text: str) -> float:
    return speech_say_interruptible(tts, text)


def _merge_phrases(left: str, right: str) -> str:
    return merge_phrases(left, right)


def _looks_incomplete_command(text: str) -> bool:
    return looks_incomplete_command(
        text,
        hotwords=SETTINGS.hotwords,
    )

def _is_accepted(meta: Dict[str, Any]) -> bool:
    """
    Совместимый helper для старых мест main.py.

    Важно:
    источник истины по accepted теперь modules.command_decision,
    а не ручная проверка intent/confidence в main.py.
    """
    decision = build_command_decision(
        meta,
        accept_conf=SETTINGS.nlu_accept_conf,
    )
    return decision.accepted


def _reply_text(router: Router, meta: Dict[str, Any]) -> str:
    return build_reply_text(
        router=router,
        meta=meta,
        accept_conf=SETTINGS.nlu_accept_conf,
        say_conf=SETTINGS.nlu_say_conf,
    )


def main(*, probe_phrases: tuple[str, ...] | None = None, desktop=None):
    stt = VoskSTT(
        model_path = SETTINGS.stt_model_small,
        samplerate = 16000,
        blocksize = 1024,
        device = SETTINGS.stt_input_device,
    )
    if desktop is not None:
        from modules.desktop_release import CHANNEL
        if CHANNEL == "lab":
            from modules.desktop_input import read
            try:
                stt.configure_input(read(desktop.paths.profile))
            except (TypeError, ValueError, OSError):
                from modules.desktop_input import Input
                stt.configure_input(Input())
                desktop.result = "Настройки входа не прочитаны · системный микрофон и малая Vosk"
    tts = EdgeTTS(
        voice=SETTINGS.tts_voice,
        rate=SETTINGS.tts_rate,
        volume=SETTINGS.tts_volume,
        pitch=SETTINGS.tts_pitch,
    )
    if desktop is not None:
        tts.manage_desktop_speech(desktop.stopping, desktop.paths.profile)
        desktop.tts = tts
    logger = JsonlLogger(
        LoggerConfig(
            enabled = SETTINGS.log_enable,
            log_path = Path(SETTINGS.log_path),
            inbox_path = Path(SETTINGS.inbox_path),
        )
    )
    if PATHS.profile is not None:
        tts.desktop_speech_event = logger.event
    learning_base = "data/learning"
    if PATHS.profile is not None:
        learning_base = str(PATHS.learning)
    diagnostic_sender = None
    if os.environ.get("SKYNETVS_DIAGNOSTIC_SYNC") == "1":
        try:
            from modules.diagnostic_sync.client import Sender, profile
            diagnostic_sender = Sender(profile())
        except Exception:
            print("[sync] diagnostic queue unavailable")
    observation_trace = RuntimeObservationTrace(
        logger, project_root=Path(__file__).resolve().parent, history_base=learning_base,
        sync_sink=diagnostic_sender.enqueue if diagnostic_sender is not None else None,
    )
    learning_memory = LearningMemory(learning_base, observation_reporter=observation_trace.observation)
    observation_trace.session_started()

    event_q: queue.Queue[dict] = (
        queue.Queue()
    )

    def emit_event(evt: dict) -> None:
        if desktop is not None and evt.get("type") == "phrase":
            evt = dict(evt, listening_epoch=desktop.epoch)
        event_q.put(evt)

    def on_timer_fired(
        event: TimerFiredEvent,
    ) -> None:
        emit_event(
            {
                "type": "timer_fired",
                "timer": {
                    "token": event.token,
                    "duration_seconds": (
                        event.duration_seconds
                    ),
                    "started_at": (
                        event.started_at
                    ),
                    "deadline": event.deadline,
                    "fired_at": event.fired_at,
                },
            }
        )

    timer_service = TimerService(
        on_fired=on_timer_fired,
    )

    def on_reminder_fired(event: ReminderFiredEvent) -> None:
        emit_event(build_reminder_fired_queue_event(event))

    reminder_service: ReminderService | None = None
    reminder_error = ""
    reminder_path = PATHS.data / "reminders.json"

    try:
        reminder_path.parent.mkdir(parents=True, exist_ok=True)

        reminder_repository = ReminderRepository(reminder_path)
        reminder_service = ReminderService(
            repository=reminder_repository,
            on_fired=on_reminder_fired,
        )

        snapshot = reminder_service.status()

        print(f"[REMINDER] enabled: active={snapshot.count}")
        logger.event(
            "reminder_service_started",
            {
                "path": str(reminder_path),
                "active_count": snapshot.count,
                "scheduled_reminder_id": snapshot.scheduled_reminder_id,
            },
        )
    except Exception as e:
        reminder_error = str(e)
        print(f"[REMINDER] disabled: {e}")
        logger.event(
            "reminder_service_init_failed",
            {
                "path": str(reminder_path),
                "error": str(e),
            },
        )

    whisper = None
    if SETTINGS.whisper_enable:
        try:
            from modules.stt_whisper import WhisperRefiner
            whisper = WhisperRefiner(model_name=SETTINGS.whisper_model, language=SETTINGS.whisper_lang)
            print(f"[WHISPER] enabled: model={SETTINGS.whisper_model} lang={SETTINGS.whisper_lang}")
        except Exception as e:
            whisper = None
            print(f"[WHISPER] disabled: {e}")

    audio_error = ""

    try:
        audio = AudioControl(validate_on_init=False)
    except Exception as e:
        audio = None
        audio_error = str(e)
        print(f"[AUDIO] disabled: {e}")

    audio_output_error = ""

    try:
        audio_output = AudioOutputControl(
            headphones_name=SETTINGS.audio_output_headphones,
            speakers_name=SETTINGS.audio_output_speakers,
        )
        audio_output.debug_dump_devices()
    except Exception as e:
        audio_output = None
        audio_output_error = str(e)
        print(f"[AUDIO_OUTPUT] disabled: {e}")

    screenshot_service = ScreenshotService(str(PATHS.data / "screenshots") if PATHS.profile else "data/screenshots")
    weather_service = WeatherService()
    typing_service = TypingService()
    window_context_service = WindowContextService()

    def collect_runtime_health():
        return collect_runtime_service_health(
            stt=stt,
            stt_model_path=SETTINGS.stt_model_small,
            tts=tts,
            audio=audio,
            audio_output=audio_output,
            weather_service=weather_service,
            timer_service=timer_service,
            reminder_service=reminder_service,
            audio_error=audio_error,
            audio_output_error=audio_output_error,
            reminder_error=reminder_error,
            reminder_path=str(reminder_path),
        )

    def collect_and_publish_runtime_health(*, print_report: bool):
        report = collect_runtime_health()
        publish_runtime_service_health(
            report,
            event_func=logger.event,
            print_func=print if print_report else None,
        )
        return report

    developer_task_ui_launcher = DeveloperTaskUiLauncher()
    voice_lifecycle = VoiceLifecycle()

    actions = Actions(
        audio=audio,
        volume_step=SETTINGS.volume_step,
        audio_output=audio_output,
        screenshot_service=screenshot_service,
        recording_action=desktop.record_command if desktop is not None else None,
        weather_service=weather_service,
        typing_service=typing_service,
        window_context_service=window_context_service,
        timer_service=timer_service,
        reminder_service=reminder_service,
        event_func=logger.event,
        runtime_health_provider=lambda: collect_and_publish_runtime_health(print_report=False),
        developer_task_ui_launch=developer_task_ui_launcher.open,
        lifecycle_request=voice_lifecycle.request,
    )

    timer_start_handler = actions._exec_set_timer
    timer_cancel_handler = actions._exec_cancel_timer
    timer_action_owner, timer_actions = compose_timer_action_runtime(
        start_timer=lambda seconds, _handler=timer_start_handler: _handler(
            {"duration_seconds": seconds}
        ),
        cancel_timer=lambda _handler=timer_cancel_handler: _handler({}),
    )

    router = Router(actions, settings=SETTINGS)

    volume_change_handler = actions._execute_audio_control

    def execute_boundary_volume(intent: str, delta: int, _handler=volume_change_handler):
        state = _handler(
            intent=intent,
            operation="change_volume",
            request={"delta": delta},
            slots={},
            action=lambda audio_control: audio_control.change_volume(delta),
        )
        return state.volume, state.muted

    volume_action_owner, volume_actions = compose_volume_action_runtime(
        step=SETTINGS.volume_step,
        change_volume=execute_boundary_volume,
        remember_volume_success=router.remember_boundary_volume_success,
    )

    runtime_health_monitor = RuntimeServiceHealthMonitor(
        enabled=SETTINGS.runtime_health_monitor_enable,
        interval_sec=SETTINGS.runtime_health_monitor_interval_sec,
    )

    print("[BOOT] SkynetVS")
    print("[INFO] Скажи: 'Скайнет' / 'Skynet'")
    print(f"[STT] small model: {SETTINGS.stt_model_small}")

    runtime_health_report = collect_and_publish_runtime_health(print_report=True)
    runtime_health_monitor.set_baseline(runtime_health_report)

    if runtime_health_monitor.enabled:
        print(f"[HEALTH] monitor enabled: interval={runtime_health_monitor.interval_sec:.1f}s")
    else:
        print("[HEALTH] monitor disabled")

    if SETTINGS.stt_model_large:
        print(f"[STT] loading large model in background: {SETTINGS.stt_model_large}")
        stt.load_model_async(
            SETTINGS.stt_model_large,
            on_swapped=lambda: print("[STT] large model loaded (will switch automatically)"),
        )

    last_tts_end = 0.0
    ack_ignore_until = 0.0
    pending_command_wait_sec = 1.2
    cmd_timer: threading.Timer | None = None
    cmd_window_token = 0
    mode_manager = ModeManager()
    if desktop is not None:
        desktop.mode = mode_manager

    def current_mode_name() -> str:
        if mode_manager.is_dictation_mode():
            return "dictation"
        if mode_manager.is_command_window_open():
            return "command_window"
        return "direct"

    def cancel_cmd_timer() -> None:
        nonlocal cmd_timer
        if cmd_timer is not None:
            try:
                cmd_timer.cancel()
            except Exception:
                pass
            cmd_timer = None

    def schedule_cmd_timeout() -> None:
        nonlocal cmd_timer, cmd_window_token
        cancel_cmd_timer()
        cmd_window_token += 1
        token = cmd_window_token

        def _fire() -> None:
            emit_event({"type": "cmd_timeout", "token": token})

        cmd_timer = threading.Timer(SETTINGS.command_window_sec, _fire)
        cmd_timer.daemon = True
        cmd_timer.start()

    def open_cmd_window() -> None:
        mode_manager.open_command_window()
        logger.event("cmd_window_open", {"deadline_sec": SETTINGS.command_window_sec, "ack": SETTINGS.ack_text})
        schedule_cmd_timeout()

    def extend_cmd_window() -> None:
        if mode_manager.is_command_window_open():
            schedule_cmd_timeout()
            logger.event("cmd_window_extend", {"deadline_sec": SETTINGS.command_window_sec})

    def close_cmd_window(reason: str, *, speak_close: bool) -> None:
        nonlocal last_tts_end
        if not mode_manager.is_command_window_open():
            return
        mode_manager.close_command_window()
        cancel_cmd_timer()
        print("⬛ [SKYNET] окно команды закрыто")
        logger.event(reason, {})
        if speak_close:
            last_tts_end = say(stt, tts, "Окно команды закрыто")

    def stt_producer() -> None:
        try:
            for phrase in stt.listen_phrases():
                emit_event({"type": "phrase", "text": phrase})
        except Exception as e:
            emit_event({"type": "stt_error", "error": str(e)})

    producer = None
    if desktop is not None:
        desktop.attach(stt, emit_event)
    if probe_phrases is None:
        producer = threading.Thread(target=stt_producer, daemon=True)
        producer.start()

    def command_reply(meta):
        text = _reply_text(router, dict(meta))
        if desktop is not None:
            desktop.reply = text
        return text

    command_processor = CommandProcessor(
        router=router,
        logger=logger,
        whisper=whisper,
        stt=stt,
        tts=tts,
        settings=SETTINGS,
        learning_memory=learning_memory,
        mode_manager=mode_manager,
        say_func=say,
        say_interruptible_func=say_interruptible,
        reply_text_func=command_reply,
        current_mode_name_func=current_mode_name,
        cancel_cmd_timer_func=cancel_cmd_timer,
        timer_actions=timer_actions,
        volume_actions=volume_actions,
        print_func=print,
    )

    def handle_command_text(command_text: str, *, immediate_label: str, desktop=None) -> dict[str, Any]:
        nonlocal last_tts_end

        if desktop is not None:
            desktop.begin(command_text)
        with observation_trace.command():
            result = command_processor.process(
                command_text,
                immediate_label=immediate_label,
            )

        if result.last_tts_end is not None:
            last_tts_end = result.last_tts_end

        if desktop is not None:
            desktop.finish(result)
        return result.meta

    # M084 preview: a single built-in control enters teaching of an existing,
    # harmless GREET intent. No new NLU model, action or project file write.
    # The fixed control phrase is not an application-command hardcode.
    def report_learning_event(event: Any) -> None:
        nonlocal last_tts_end
        if event.message:
            last_tts_end = say(stt, tts, event.message)

    learning_confirmation_hook = handle_pending_confirmation_phrase
    try:
        learning_data = json.loads(
            (Path(__file__).resolve().parent / "data" / "intents.json").read_text(encoding="utf-8")
        )
        learning_dialogue = ConfirmedVoiceLearning(
            data=learning_data,
            operator_allowed_intents=frozenset({"GREET"}),
        )
        learning_outbox = ConfirmedLearningOutbox(
            data_dir=PATHS.data,
            intents_path=PATHS.resources / "data" / "intents.json",
            allowed_intents=frozenset({"GREET"}),
        )
        learning_bridge = VoiceLearningConfirmationBridge(
            dialogue=learning_dialogue,
            persist_confirmed=learning_outbox,
            ordinary_confirmation=handle_pending_confirmation_phrase,
            mode_manager=mode_manager,
            result_type=ConfirmationRuntimeResult,
            has_hotword=has_hotword,
            strip_hotword=strip_hotword,
            report_event=report_learning_event,
        )
        learning_confirmation_hook = VoiceLearningEntryPort(
            bridge=learning_bridge,
            has_hotword=has_hotword,
            strip_hotword=strip_hotword,
            operator_start_intent="GREET",
            predict_nlu_intent=predict,
            result_type=ConfirmationRuntimeResult,
            report_start=report_learning_event,
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"[LEARNING] preview disabled: {type(exc).__name__}")

    phrase_event_processor = PhraseEventProcessor(
        tts=tts,
        stt=stt,
        logger=logger,
        settings=SETTINGS,
        mode_manager=mode_manager,
        learning_memory=learning_memory,
        typing_service=typing_service,
        say_func=say,
        has_hotword_func=has_hotword,
        strip_hotword_func=strip_hotword,
        is_only_hotword_func=is_only_hotword,
        norm_func=norm,
        is_dictation_stop_phrase_func=is_dictation_stop_phrase,
        predict_func=predict,
        is_accepted_func=_is_accepted,
        pick_named_response_func=pick_named_response,
        is_confirmation_yes_func=is_confirmation_yes,
        is_confirmation_no_func=is_confirmation_no,
        current_mode_name_func=current_mode_name,
        handle_command_text_func=partial(handle_command_text, desktop=desktop),
        open_cmd_window_func=open_cmd_window,
        extend_cmd_window_func=extend_cmd_window,
        close_cmd_window_func=close_cmd_window,
        merge_phrases_func=_merge_phrases,
        looks_incomplete_command_func=_looks_incomplete_command,
        pending_command_wait_sec=pending_command_wait_sec,
        normalize_func=normalize_command_text,
        should_ignore_during_ack_window_func=should_ignore_during_ack_window,
        router=router,
        print_func=print,
        time_func=time.time,
        pending_confirmation_func=learning_confirmation_hook,
    )

    def handle_cmd_timeout_event(evt: dict) -> None:
        if mode_manager.is_command_window_open() and int(evt.get("token") or -1) == cmd_window_token:
            close_cmd_window("cmd_window_close_timeout", speak_close=True)

    def handle_phrase_event(evt: dict) -> None:
        nonlocal last_tts_end, ack_ignore_until

        with observation_trace.phrase():
            result = phrase_event_processor.process_phrase(
                evt.get("text") or "",
                last_tts_end=last_tts_end,
                ack_ignore_until=ack_ignore_until,
            )
            observation_trace.phrase_returned(result.reason)

        if result.last_tts_end is not None:
            last_tts_end = result.last_tts_end

        if result.ack_ignore_until is not None:
            ack_ignore_until = result.ack_ignore_until

    def handle_timer_fired_event(
        evt: dict,
    ) -> None:
        nonlocal last_tts_end

        payload = dict(
            evt.get("timer") or {}
        )

        event_token = int(
            payload.get("token") or -1
        )

        current_token = (
            timer_service.status().token
        )

        # Callback мог уже положить событие в queue,
        # после чего пользователь отменил или
        # заменил timer.
        if event_token != current_token:
            logger.event(
                "timer_fired_stale_ignored",
                {
                    **payload,
                    "current_token": (
                        current_token
                    ),
                },
            )
            return

        print("⏰ [TIMER] Таймер завершён")

        logger.event(
            "timer_fired",
            payload,
        )

        last_tts_end = say(
            stt,
            tts,
            "Таймер завершён",
        )

    def handle_reminder_fired_event(evt: dict) -> None:
        nonlocal last_tts_end

        payload = dict(evt.get("reminder") or {})
        message = build_reminder_fired_message(payload)

        print(f"⏰ [REMINDER] {message}")
        logger.event("reminder_fired", payload)

        last_tts_end = say(stt, tts, message)

    def log_runtime_health_monitor_event(
        kind: str,
        payload: dict[str, Any],
    ) -> None:
        try:
            logger.event(kind, payload)
        except Exception as e:
            print(f"[HEALTH] monitor log failed: {e}")

    def handle_runtime_health_monitor_poll() -> None:
        result = runtime_health_monitor.poll_if_due(
            collect_runtime_health
        )

        if not result.attempted:
            return

        if result.error:
            if result.error_changed:
                print(f"[HEALTH] monitor failed: {result.error}")
                log_runtime_health_monitor_event(
                    "runtime_service_health_monitor_failed",
                    {
                        "error": result.error,
                        "interval_sec": runtime_health_monitor.interval_sec,
                    },
                )
            return

        if result.recovered_from_error:
            print("[HEALTH] monitor recovered")
            log_runtime_health_monitor_event(
                "runtime_service_health_monitor_recovered",
                {
                    "previous_error": result.recovered_from_error,
                    "interval_sec": runtime_health_monitor.interval_sec,
                },
            )

        if result.transition is not None:
            publish_runtime_service_health_transition(
                result.transition,
                event_func=logger.event,
                print_func=print,
            )

    if probe_phrases is not None:
        for phrase in probe_phrases:
            emit_event({"type": "phrase", "text": phrase})
        emit_event({"type": "preview_input_finished"})
    observation_trace.loop_ready()
    try:
        while True:
            if desktop is not None:
                desktop.loop_ready = True
                if desktop.stopping.is_set():
                    break
            handle_runtime_health_monitor_poll()

            try:
                evt = event_q.get(
                    timeout=runtime_health_monitor.seconds_until_poll()
                )
            except queue.Empty:
                continue

            event_type = evt.get("type")

            if probe_phrases is not None and event_type == "preview_input_finished":
                break

            if desktop is not None and desktop.stopping.is_set():
                break
            if desktop is not None and event_type == "desktop_voice_sample":
                from modules.desktop_voice import SAMPLE, sample_choice
                token = sample_choice.set(evt["choice"])
                try:
                    desktop.sample_result = "Воспроизведение…"
                    speech_say(stt, tts, SAMPLE)
                    desktop.sample_result = "Пример завершён."
                except SpeechOutputError as error:
                    desktop.sample_result = "Не удалось воспроизвести пример. Проверьте голос и аудиовыход."
                    logger.event("voice_sample_failed", {"error_type": type(error).__name__})
                finally:
                    sample_choice.reset(token)
                    desktop.sample_pending = False
                continue
            if event_type == "stt_error":
                if desktop is not None:
                    desktop.error("Микрофон недоступен", evt.get("error"))
                print(f"[STT] producer error: {evt.get('error')}")
                logger.event("stt_error", {"error": evt.get("error")})
                continue

            if event_type == "cmd_timeout":
                handle_cmd_timeout_event(evt)
                continue

            if event_type == "timer_fired":
                handle_timer_fired_event(evt)
                continue

            if event_type == "reminder_fired":
                handle_reminder_fired_event(evt)
                continue

            if event_type == "phrase":
                if desktop is not None and (desktop.paused or evt.get("listening_epoch") != desktop.epoch):
                    continue
                try:
                    handle_phrase_event(evt)
                except SpeechOutputError as error:
                    if desktop is not None:
                        desktop.voice_failed()
                    print(f"[SPEECH] Голосовой ответ недоступен ({type(error).__name__}). Ожидаю команду.")
                    try:
                        logger.event("phrase_speech_failed", {"error_type": type(error).__name__,
                                                              "cause": type(error.__cause__ or error).__name__,
                                                              "retry_queued": False})
                    except Exception:
                        pass
                    continue
                if voice_lifecycle.requested is not None:
                    print("[LIFECYCLE] confirmed " + voice_lifecycle.requested)
                    break
                continue
    except KeyboardInterrupt:
        print("\n[STOP] SkynetVS")
    finally:
        observation_trace.loop_exited()
        if desktop is not None:
            stt.close_input()
            if producer is not None:
                producer.join()
        if diagnostic_sender is not None:
            diagnostic_sender.stop()
        try:
            volume_action_owner.close()
        except Exception as e:
            print(f"[WARN] volume action boundary close failed: {type(e).__name__}")

        try:
            timer_action_owner.close()
        except Exception as e:
            print(f"[WARN] timer action boundary close failed: {type(e).__name__}")

        shutdown_runtime_services(
            cancel_command_timer_func=cancel_cmd_timer,
            tts=tts,
            timer_service=timer_service,
            reminder_service=reminder_service,
            event_func=logger.event,
            print_func=print,
        )

    if voice_lifecycle.requested == "restart":
        if os.environ.get("SKYNETVS_IDE_SUPERVISOR") == "1":
            # M104: PyCharm Run supervisor remains alive and relaunches after
            # this child has fully exited. Never spawn the M103 detached helper.
            print("[LIFECYCLE] IDE supervisor restart requested", flush=True)
            raise SystemExit(75)
        try:
            # Only after the main loop and the existing shutdown/finally path.
            schedule_restart_after_exit(parent_pid=os.getpid())
        except Exception as exc:
            print("[LIFECYCLE] restart scheduling failed: " + type(exc).__name__)

if __name__ == "__main__":
    main()
