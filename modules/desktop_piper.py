"""Bounded Desktop renderers. Each utterance uses one snapshot of its voice settings."""
import audioop
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
import winsound

from modules.desktop_speech import PhaseFailed, SpeechSupervisor

MAX_WAVE = 16 * 1024 * 1024


def play_wave():
    # An owned, disposable player lets the parent interrupt even a blocked driver.
    data = sys.stdin.buffer.read(MAX_WAVE + 1)
    if not 44 < len(data) <= MAX_WAVE:
        return 2
    winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    return 0


class PiperSupervisor(SpeechSupervisor):
    def __init__(self, stopping, event, profile):
        super().__init__(stopping, event)
        self.profile = profile
        self.provider = "piper"

    def pipe(self, args, data, out, phase, seconds):
        self.ensure_running()
        with tempfile.TemporaryFile() as inp:
            inp.write(data)
            inp.seek(0)
            proc = subprocess.Popen(args, stdin=inp, stdout=out, stderr=subprocess.DEVNULL,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.wait(proc, phase, seconds)

    def synthesize_local(self, request, path, choice):
        from modules import desktop_voice as settings
        self.ensure_running()
        text = " ".join(request["text"].split())
        encoded = text.encode("utf8")
        if not 0 < len(encoded) <= 32768:
            raise PhaseFailed("Недопустимый размер речевого ответа.")
        self.provider = "piper" if choice.voice == "ruslan" else "windows_local"
        if choice.voice == "ruslan":
            folder = Path(sys._MEIPASS) / "voice"
            args = [folder / "piper.exe", "-q", "-m", folder / "ruslan.onnx",
                    "--espeak_data", folder / "espeak-ng-data",
                    "--length_scale", str(100 / choice.speed), "-f", path]
            if settings.PATTERN.search(text):
                with tempfile.TemporaryFile() as phones:
                    self.pipe([sys.executable, "--voice-phonemes"], encoded, phones, "phonemization", 5)
                    phones.seek(0)
                    encoded = phones.read(256 * 1024 + 1)
                if not 0 < len(encoded) <= 256 * 1024:
                    raise PhaseFailed("Некорректный результат фонемизации.")
                args.extend(["--config", folder / "ruslan-ipa.json"])
            self.pipe(args, encoded + b"\n", subprocess.DEVNULL, "piper_synthesis", 12)
        else:
            from modules.desktop_winvoice import command
            payload = dict(token=settings.WINDOWS[choice.voice][0], speed=choice.speed, ssml=settings.ssml(text))
            with open(path, "wb") as out:
                self.pipe(command(), json.dumps(payload).encode("ascii"), out, "windows_local_synthesis", 12)
        PiperSupervisor.media_budget(path)
        if choice.volume != 100:
            with wave.open(str(path), "rb") as wav:
                params = wav.getparams()
                frames = wav.readframes(params.nframes)
            with wave.open(str(path), "wb") as wav:
                wav.setparams(params)
                wav.writeframes(audioop.mul(frames, 2, choice.volume / 100))
        self.event("local_voice_rendered", voice=choice.voice, speed=choice.speed, volume=choice.volume)

    @staticmethod
    def media_budget(path):
        size = Path(path).stat().st_size
        if not 44 < size <= MAX_WAVE:
            raise PhaseFailed("Локальный голос вернул некорректный звук.")
        try:
            with wave.open(str(path), "rb") as wav:
                if wav.getframerate() not in (16000, 22050, 24000, 44100, 48000) or (wav.getnchannels(), wav.getsampwidth()) != (1, 2):
                    raise PhaseFailed("Неподдерживаемый формат локального голоса.")
                frames = wav.getnframes()
                if not 0 < frames <= (size - 44) // 2:
                    raise PhaseFailed("Неполная речевая операция.")
                return min(120, max(10, 4 + frames / wav.getframerate()))
        except (wave.Error, EOFError) as error:
            raise PhaseFailed("Повреждён заголовок звука.") from error

    def player(self, path):
        self.ensure_running()
        try:
            with open(path, "rb") as inp:
                return subprocess.Popen([sys.executable, "--play-wave"], stdin=inp,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as error:
            raise PhaseFailed("Не удалось запустить локальное воспроизведение.") from error


class DesktopVoiceSupervisor(PiperSupervisor):
    def prepare(self):
        from modules import desktop_voice as settings
        self.ensure_running()
        try:
            self.choice = settings.sample_choice.get() or settings.read(self.profile)
        except (ValueError, TypeError, OSError) as error:
            raise PhaseFailed("Проверьте настройки голоса.") from error
        return ".mp3" if self.choice.voice == settings.SVETLANA else ".wav"

    def synthesize(self, request, path):
        from dataclasses import replace
        from modules import desktop_voice as settings
        choice = self.choice
        if choice.voice != settings.SVETLANA:
            return self.synthesize_local(request, path, choice)
        self.provider = "edge"
        try:
            SpeechSupervisor.synthesize(self, dict(text=settings.edge_text(request["text"]),
                voice=settings.SVETLANA, rate=f"{choice.speed-100:+d}%",
                volume=f"{choice.volume-100:+d}%", pitch="+0Hz"), path)
        except (OSError, PhaseFailed) as error:
            self.ensure_running()
            self.event("speech_synthesis_failed", provider="edge", cause=type(error).__name__)
            if settings.sample_choice.get() is not None:
                raise
            self.event("speech_fallback", requested="edge", actual="piper")
            self.synthesize_local(request, path, replace(choice, voice="ruslan"))
            return
        self.event("edge_voice_rendered", voice=choice.voice, speed=choice.speed, volume=choice.volume)

    @staticmethod
    def media_budget(path):
        # The offline fallback writes RIFF even when a temporary MP3 name was reserved.
        with open(path, "rb") as stream:
            if stream.read(4) == b"RIFF":
                return PiperSupervisor.media_budget(path)
        return SpeechSupervisor.media_budget(path)
