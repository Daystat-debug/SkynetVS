"""Audio I/O independent of the action layer. No audio persistence for microphone input."""
import array
import base64
from collections import OrderedDict, deque
import concurrent.futures
import hashlib
import io
import ipaddress
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
from contextlib import closing,contextmanager
import socket
import subprocess
import tempfile
import threading
import time
import wave

from .profile import check
from .indication import Activity,Mic
from .mp3_acm import _AcmMp3Decoder,get_msacm32
from .voice import address,interruption,Endpoint,trace_log
from .decoder import Decoder
from .winvoice import command,edge_text,ssml


_IPV4_RE = re.compile(
    r"(?<!\d)(?<!\d\.)"
    r"(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?!\d)(?!\.\d)"
)
_IPV6_TOKEN_RE = re.compile(r"[^\s,;()\[\]<>\"'«»]+")
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")
_CLOUD_IP_PLACEHOLDER = "IP-адрес показан на экране."
_EDGE_VOICE = "ru-RU-SvetlanaNeural"
_EDGE_CACHE_MAX_LEN = 180
_EDGE_RAM_MAX_ENTRIES = 128
_EDGE_RAM_MAX_BYTES = 16 * 1024 * 1024
_EDGE_DISK_MAX_FILES = 500
_EDGE_DISK_MAX_BYTES = 32 * 1024 * 1024
_EDGE_MAX_MP3_BYTES = 5_000_000
_EDGE_WARM_IDLE_TTL_S = 5.0
_EDGE_WARM_REUSE_MAX_AGE_S = 5.0
_EDGE_STREAM_PREBUF_S = 0.048
_EDGE_CONNECT_TIMEOUT_S = 4.2
_EDGE_FIRST_AUDIO_AFTER_SSML_S = 3.5
_EDGE_PHASE1_DEADLINE_S = 6.2
_EDGE_FIRST_CHUNK_TIMEOUT_S = _EDGE_FIRST_AUDIO_AFTER_SSML_S
_EDGE_STREAM_ATTEMPTS = 2
_EDGE_STREAM_RETRY_PAUSE_S = 0.25
_EDGE_CIRCUIT_OPEN_S = 25.0
_EDGE_CIRCUIT_PROBE_TIMEOUT_S = 1.8
EDGE_PREWARM_PHRASES: tuple[str, ...] = (
    "Слушаю.",
    "Таймер запущен.",
    "Таймер истёк",
    "Таймер отменён.",
    "Активного таймера нет.",
    "Напоминание сохранено.",
    "Напоминание отменено.",
    "Пожалуйста.",
    "Отменено.",
    "Загружаю и устанавливаю обновление.",
    "Уточните точную дату, время и тему напоминания.",
    "Напоминаний нет.",
    "На сегодня напоминаний нет.",
    "По этому запросу напоминаний нет.",
    "Запускаю Яндекс Музыку.",
    "Воспроизведение началось.",
    "Воспроизведение приостановлено.",
    "Трек сменился.",
    "Предыдущий трек.",
    "Трек перемотан в начало.",
    "Установлена актуальная версия.",
    "Не удалось проверить обновления.",
    "Не удалось скачать обновление.",
    "Сначала остановите запись перед обновлением.",
    "Снимок сохранён и скопирован в буфер обмена.",
    "Диктовка включена.",
    "Диктовка выключена.",
    "Текст вставлен.",
    "Откройте окно программы, куда нужно ввести текст.",
    "Завершённых записей пока нет.",
    "Все команды выполнены.",
    "Очередь остановлена.",
    "Открываю папку снимков.",
    "Открываю папку записей.",
    "Очистить корзину безвозвратно? Скажите «Подтверждаю очистку» или «Отмена».",
    "Перезапустить помощника?",
    "Активно окно: Антигравити.",
    "Активно окно: Гугл Хром.",
    "Активно окно: Ви Эс Код.",
    "Активно окно: Телеграм.",
    "Активно окно: Дискорд.",
    "Активно окно: Блокнот.",
    "Активно окно: Проводник.",
    "Активно окно: Калькулятор.",
    "Активно окно: Диспетчер задач.",
    "Активно окно: Яндекс Музыка.",
    "Активно окно: Браузер.",
    "Активно окно: Chrome.",
    "Активно окно: Edge.",
    "Активно окно: Discord.",
    "Активно окно: VS Code.",
    "Активно окно: Терминал.",
    "Активно окно: PowerShell.",
    "Активно окно: Командная строка.",
    "Активно окно: Telegram.",
    "Активно окно: SkynetVS.",
    "Активно окно: Яндекс Браузер.",
    "Активно окно: Google Chrome.",
    "Активно окно: Microsoft Edge.",
    "Активно окно: Firefox.",
    "Активно окно: Opera.",
    "Активно окно: Brave.",
    "Активно окно: Word.",
    "Активно окно: Excel.",
    "Активно окно: PowerPoint.",
    "Активно окно: Paint.",
    "Активно окно: VLC.",
    "Активно окно: Spotify.",
    "Активно окно: Steam.",
    "Активно окно: OBS Studio.",
    "Активно окно: PyCharm.",
    "Здравствуйте!",
    "Видео запущено.",
    "Видео поставлено на паузу.",
    "Сделала громче.",
    "Сделала тише.",
    "Громкость установлена.",
    "Звук выключен.",
    "Звук включён.",
    "Открыла память.",
    "Окно приложения открыто.",
    "Папка открыта.",
    "Диспетчер задач открыт.",
    "Выбранное окно закрыто.",
    "Открываю сайт в браузере.",
    "Открываю YouTube.",
    "Открываю параметры Windows.",
    "Открываю поиск в Google.",
    "Открываю поиск на YouTube.",
    "В каких единицах?",
    "На какое время?",
    "Заменить текущий таймер?",
    "Где искать? Гугл или Ютуб?",
    "IP-адрес показан на экране.",
    "Сведения об окне показаны в помощнике.",
    "Снимок сохранён в профиле.",
    "Идёт запись звука.",
    "Идёт запись экрана.",
    "Запись завершена. Файл в папке профиля.",
    "Запись сохранена в папку Записи SkynetVS.",
    "Активной записи нет.",
    "Звук переключён на наушники.",
    "Звук переключён на колонки.",
    "Аудиовыход изменён.",
    "Нужное состояние уже установлено.",
    "Это приложение сейчас не открыто.",
    "Эта папка уже открыта в Проводнике.",
    "Закрыть окно Блокнота?",
    "Закрыть окно Проводника?",
    "Закрыть окно Калькулятора?",
    "Закрыть окно браузера?",
    "Закрыть окно Discord?",
    "Закрыть Диспетчер задач?",
    "Закрыть выбранное окно?",
    "Закрыть активное окно?",
    "Открыто несколько окон. Какое закрыть?",
    "Разрешить действие Windows?",
    "Очистить корзину безвозвратно?",
    "Заблокировать экран Windows?",
    "Завершить работу помощника?",
    "Начать запись экрана?",
    "Начать запись звука?",
    "Сохранить копию записи?",
    "Применить изменение в тексте?",
    "Подтвердить действие?",
    "Раздел обучения открыт.",
    "Привязка сохранена.",
    "Сохранить привязку?",
    "Подтвердить операцию?",
    "Какое напоминание отменить?",
    "Назовите номер из списка на экране.",
    "Переключила на следующее видео.",
    "Вернула предыдущее видео.",
    "Видео перемотано в начало.",
    "Позиция возвращена к началу трека.",
    "Добавлена новая строка.",
    "Текст удалён.",
    "Добавлена табуляция.",
    "Корзина пуста.",
    "Копия сохранена.",
    "Предложение отменено.",
    "Результат показан в окне помощника.",
    "Не удалось однозначно разобрать команду.",
    "Назовите номер окна из списка (например, «первое» или «второе») или выберите его кнопкой.",
    "Открыто несколько окон этого приложения. Выберите нужное на странице «Окна и запись».",
    "Сначала привяжите окно на странице «Окна и запись».",
    "Сначала включите режим диктовки.",
    "Нет активного проигрывателя.",
    "Яндекс Музыка сейчас не запущена или в ней не выбран трек.",
    "В браузере сейчас нет открытого видео или плеера.",
    "Подходящего напоминания нет.",
    "На это время уже есть такое напоминание.",
    "Сеть отключена в настройках этого сеанса.",
    "Укажите текст для поиска.",
    "Вопрос устарел или условия изменились. Повторите команду целиком.",
    "Состояние изменилось или истёк срок подтверждения.",
    "В корзине нет объектов для удаления.",
    "Очистка корзины отключена. Для неё нужно отдельное разрешение в настройках.",
    "Для очистки корзины скажите «Подтверждаю очистку» или «Отмена».",
    "Очистка не подтверждена. Часть объектов могла быть удалена. Проверьте корзину и диагностику. Повтора не было.",
)


def _contains_ipv6(text: str) -> bool:
    if ":" not in text:
        return False
    for match in _IPV6_TOKEN_RE.finditer(text):
        tok = match.group(0)
        if tok.count(":") < 2:
            continue
        # Strip optional leading label prefix like "IPv6:fe80::1" when prefix is not pure hex.
        if "::" in tok or tok.count(":") >= 7:
            head, sep, tail = tok.partition(":")
            if sep and head and not all(c in _HEX_CHARS for c in head):
                tok = tail
        tok = tok.split("%", 1)[0].rstrip(".!?")
        if tok.endswith(":") and not tok.endswith("::"):
            tok = tok[:-1]
        if not tok or not any(c in _HEX_CHARS for c in tok):
            continue
        try:
            ipaddress.IPv6Address(tok)
            return True
        except ValueError:
            pass
    return False


_MEDIAPLAYER_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName presentationCore
Add-Type -AssemblyName WindowsBase
$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$uri = [Uri]::new([string]$payload.path)
$disp = [System.Windows.Threading.Dispatcher]::CurrentDispatcher
function Pump-Disp {
    $frame = New-Object System.Windows.Threading.DispatcherFrame
    $null = $disp.BeginInvoke(
        [System.Windows.Threading.DispatcherPriority]::Background,
        [System.Windows.Threading.DispatcherOperationCallback]{ param($arg) $arg.Continue = $false; $null },
        $frame
    )
    [System.Windows.Threading.Dispatcher]::PushFrame($frame)
}
$player = New-Object System.Windows.Media.MediaPlayer
$script:opened = $false
$script:ended = $false
$script:failed = $false
$player.add_MediaOpened({ $script:opened = $true })
$player.add_MediaEnded({ $script:ended = $true })
$player.add_MediaFailed({ $script:failed = $true })
try {
    $player.Volume = 1.0
    $player.Open($uri)
    $openDeadline = [DateTime]::UtcNow.AddSeconds(10)
    while (-not $script:opened -and -not $script:failed -and -not $player.NaturalDuration.HasTimeSpan -and [DateTime]::UtcNow -lt $openDeadline) {
        Pump-Disp
        Start-Sleep -Milliseconds 25
    }
    if ($script:failed) { exit 2 }
    $player.Play()
    $limit = [DateTime]::UtcNow.AddSeconds(60)
    while (-not $script:ended -and -not $script:failed -and [DateTime]::UtcNow -lt $limit) {
        Pump-Disp
        if ($player.NaturalDuration.HasTimeSpan) {
            $dur = $player.NaturalDuration.TimeSpan
            if ($dur.TotalMilliseconds -gt 0 -and $player.Position -ge $dur) {
                $script:ended = $true
                break
            }
        }
        Start-Sleep -Milliseconds 30
    }
    if ($script:failed -or -not $script:ended) { exit 2 }
    exit 0
} finally {
    try { $player.Stop() } catch {}
    try { $player.Close() } catch {}
}
"""


def _edge_volume(gain: int) -> str:
    """Softly map 0..100 speech gain to Edge TTS prosody volume (-100%, or -50%..+20%)."""
    g = max(0, min(100, int(gain)))
    if g == 0:
        return "-100%"
    if g <= 85:
        pct = round(-50 + (g - 1) * 50 / 84)
    else:
        pct = round((g - 85) * 20 / 15)
    return f"{pct:+d}%"


def _edge_pcm_scale(gain: int) -> float:
    """Local int16 PCM gain multiplier for streaming Svetlana (gain=85 -> 1.0x, 100 -> ~1.18x)."""
    g = max(0, min(100, int(gain)))
    return 0.0 if g <= 0 else min(1.35, g / 85.0)


def _scale_pcm16(pcm: bytes, scale: float) -> bytes:
    """Scale 16-bit signed little-endian PCM with saturation to [-32768, 32767]."""
    even_len = len(pcm) & ~1
    if even_len <= 0:
        return b""
    if abs(scale - 1.0) < 1e-6:
        return pcm[:even_len]
    if scale <= 0.0:
        return bytes(even_len)
    samples = array.array("h")
    samples.frombytes(pcm[:even_len])
    scaled = array.array(
        "h",
        (max(-32768, min(32767, int(round(s * scale)))) for s in samples),
    )
    return scaled.tobytes()


def _edge_cache_key(speed: int, cleaned_text: str) -> str:
    payload = f"edge|{_EDGE_VOICE}|{int(speed)}|{cleaned_text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _is_edge_cacheable(sanitized_text: str, rendered_text: str, skill: str | None) -> bool:
    if not rendered_text or not rendered_text.strip():
        return False
    if len(sanitized_text) > _EDGE_CACHE_MAX_LEN or len(rendered_text) > _EDGE_CACHE_MAX_LEN:
        return False
    if _IPV4_RE.search(sanitized_text) or _contains_ipv6(sanitized_text):
        return False
    if _IPV4_RE.search(rendered_text) or _contains_ipv6(rendered_text):
        return False
    if skill == "SHOW_IP" and sanitized_text != _CLOUD_IP_PLACEHOLDER:
        return False
    return True


def _sounddevice_available() -> bool:
    try:
        import sounddevice as sd
        return getattr(sd, "RawOutputStream", None) is not None
    except Exception:
        return False


class _EdgeTtsCache:
    """Two-tier RAM + lazy atomic disk LRU cache for Edge TTS MP3 bytes."""

    def __init__(
        self,
        *,
        ram_max_entries: int = _EDGE_RAM_MAX_ENTRIES,
        ram_max_bytes: int = _EDGE_RAM_MAX_BYTES,
        disk_max_files: int = _EDGE_DISK_MAX_FILES,
        disk_max_bytes: int = _EDGE_DISK_MAX_BYTES,
    ):
        self._lock = threading.Lock()
        self._ram: OrderedDict[str, bytes] = OrderedDict()
        self._ram_bytes = 0
        self._ram_max_entries = max(1, int(ram_max_entries))
        self._ram_max_bytes = max(4096, int(ram_max_bytes))
        self._disk_max_files = max(1, int(disk_max_files))
        self._disk_max_bytes = max(4096, int(disk_max_bytes))

    def _ram_put_locked(self, key: str, data: bytes) -> None:
        old = self._ram.pop(key, None)
        if old is not None:
            self._ram_bytes -= len(old)
        if len(data) > self._ram_max_bytes:
            return
        self._ram[key] = data
        self._ram_bytes += len(data)
        while len(self._ram) > self._ram_max_entries or self._ram_bytes > self._ram_max_bytes:
            _, evicted = self._ram.popitem(last=False)
            self._ram_bytes -= len(evicted)

    def has(self, key: str, disk_dir: Path | None = None) -> bool:
        with self._lock:
            if key in self._ram:
                return True
        if disk_dir is not None:
            try:
                path = Path(disk_dir) / f"{key}.mp3"
                if path.is_file():
                    size = path.stat().st_size
                    return 0 < size <= _EDGE_MAX_MP3_BYTES
            except OSError:
                return False
        return False

    def get(self, key: str, disk_dir: Path | None = None) -> bytes | None:
        with self._lock:
            hit = self._ram.get(key)
            if hit is not None:
                self._ram.move_to_end(key)
                return hit
        if disk_dir is None:
            return None
        try:
            path = Path(disk_dir) / f"{key}.mp3"
            if not path.is_file():
                return None
            size = path.stat().st_size
            if not (0 < size <= _EDGE_MAX_MP3_BYTES):
                return None
            data = path.read_bytes()
            if not data:
                return None
            try:
                os.utime(path, None)
            except OSError:
                pass
        except OSError:
            return None
        with self._lock:
            self._ram_put_locked(key, data)
        return data

    def put(self, key: str, data: bytes, disk_dir: Path | None = None) -> None:
        if not data or len(data) > _EDGE_MAX_MP3_BYTES:
            return
        with self._lock:
            self._ram_put_locked(key, data)
        if disk_dir is None:
            return
        folder = Path(disk_dir)
        tmp: Path | None = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            final = folder / f"{key}.mp3"
            tmp = folder / f".{key}.{secrets.token_hex(4)}.tmp"
            with tmp.open("wb") as fh:
                fh.write(data)
                fh.flush()
            os.replace(tmp, final)
            tmp = None
            self._prune_disk(folder)
        except OSError:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def evict(self, key: str, disk_dir: Path | None = None) -> None:
        with self._lock:
            old = self._ram.pop(key, None)
            if old is not None:
                self._ram_bytes -= len(old)
        if disk_dir is not None:
            try:
                (Path(disk_dir) / f"{key}.mp3").unlink(missing_ok=True)
            except OSError:
                pass

    def _prune_disk(self, folder: Path) -> None:
        try:
            entries: list[tuple[float, int, Path]] = []
            total_bytes = 0
            for entry in folder.iterdir():
                if not entry.is_file() or entry.suffix != ".mp3":
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                entries.append((st.st_mtime, st.st_size, entry))
                total_bytes += st.st_size
            if len(entries) <= self._disk_max_files and total_bytes <= self._disk_max_bytes:
                return
            entries.sort(key=lambda item: item[0])
            count = len(entries)
            for _, size, path in entries:
                if count <= self._disk_max_files and total_bytes <= self._disk_max_bytes:
                    break
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    continue
                count -= 1
                total_bytes -= size
        except OSError:
            pass


class _EdgeWarmClient:
    """Thread-safe warm standby IPv4 WebSocket client for Edge TTS streaming."""

    def __init__(
        self,
        *,
        idle_ttl_s: float = _EDGE_WARM_IDLE_TTL_S,
        reuse_max_age_s: float = _EDGE_WARM_REUSE_MAX_AGE_S,
        wss_url: str | None = None,
    ):
        self._idle_ttl_s = max(0.15, float(idle_ttl_s))
        self._reuse_max_age_s = max(0.15, float(reuse_max_age_s))
        self._wss_url_override = wss_url
        self._state_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._loop = None
        self._closed = False
        self._warm_ready = False

        # Loop-owned state (accessed only on self._loop):
        self._session = None
        self._session_family: int = socket.AF_INET
        self._warm_ws = None
        self._warm_opened_at: float = 0.0
        self._warm_last_used_at: float = 0.0
        self._warm_deadline: float = 0.0
        self._idle_handle = None
        self._warm_task = None

        # Lightweight observability counters:
        self._stats = {
            "connects": 0,
            "warm_hits": 0,
            "warm_retries": 0,
            "reuses": 0,
            "idle_closes": 0,
            "drm_retries": 0,
            "family_fallbacks": 0,
        }

    def stats(self) -> dict:
        with self._state_lock:
            out = dict(self._stats)
            out["warm_ready"] = bool(self._warm_ready)
            out["closed"] = bool(self._closed)
            out["family"] = int(self._session_family)
            return out

    def has_warm_socket(self) -> bool:
        with self._state_lock:
            return bool(self._warm_ready and not self._closed)

    def _set_warm_ready(self, flag: bool) -> None:
        with self._state_lock:
            self._warm_ready = bool(flag)

    def _inc_stat(self, key: str) -> None:
        with self._state_lock:
            self._stats[key] = self._stats.get(key, 0) + 1

    def _ensure_loop(self):
        with self._state_lock:
            if self._closed:
                return None
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            ready = threading.Event()
            holder: list = [None]

            def _loop_main() -> None:
                import asyncio
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                holder[0] = loop
                with self._state_lock:
                    self._loop = loop
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    try:
                        loop.run_until_complete(self._shutdown_on_loop())
                    except Exception:
                        pass
                    try:
                        pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                        for t in pending:
                            t.cancel()
                        if pending:
                            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    except Exception:
                        pass
                    try:
                        loop.close()
                    except Exception:
                        pass
                    with self._state_lock:
                        if self._loop is loop:
                            self._loop = None
                        self._warm_ready = False

            thread = threading.Thread(target=_loop_main, name="skynet-edge-warm", daemon=True)
            self._thread = thread
            thread.start()
        ready.wait(timeout=3.0)
        return holder[0]

    def submit(self, coro) -> concurrent.futures.Future | None:
        import asyncio
        loop = self._ensure_loop()
        if loop is None or loop.is_closed():
            coro.close()
            return None
        try:
            return asyncio.run_coroutine_threadsafe(coro, loop)
        except RuntimeError:
            coro.close()
            return None

    def warm(self) -> concurrent.futures.Future | None:
        with self._state_lock:
            if self._closed:
                return None
        return self.submit(self._warm_on_loop())

    def warm_session(self) -> concurrent.futures.Future | None:
        with self._state_lock:
            if self._closed:
                return None
        return self.submit(self._warm_session_on_loop())

    def drop_warm(self, *, wait: bool = False, timeout: float = 1.5) -> None:
        with self._state_lock:
            loop = self._loop
        if loop is None or loop.is_closed():
            self._set_warm_ready(False)
            return
        import asyncio
        try:
            fut = asyncio.run_coroutine_threadsafe(self._drop_warm_on_loop(), loop)
        except RuntimeError:
            self._set_warm_ready(False)
            return
        if wait:
            try:
                fut.result(timeout=timeout)
            except Exception:
                pass

    def close(self, timeout: float = 2.5) -> None:
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
            self._warm_ready = False
            loop = self._loop
            thread = self._thread
        if loop is not None and not loop.is_closed():
            import asyncio
            try:
                fut = asyncio.run_coroutine_threadsafe(self._shutdown_on_loop(), loop)
                fut.result(timeout=min(1.5, timeout))
            except Exception:
                pass
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    @staticmethod
    async def _safe_close_ws(ws) -> None:
        if ws is None:
            return
        try:
            if not ws.closed:
                await ws.close()
        except Exception:
            pass

    def _cancel_idle_timer_on_loop(self) -> None:
        if self._idle_handle is not None:
            try:
                self._idle_handle.cancel()
            except Exception:
                pass
            self._idle_handle = None

    def _schedule_idle_timer_on_loop(self, delay: float) -> None:
        self._cancel_idle_timer_on_loop()
        loop = self._loop
        if loop is None or loop.is_closed() or self._closed:
            return

        def _on_idle_timeout() -> None:
            self._idle_handle = None
            if self._loop is not None and not self._loop.is_closed():
                self._loop.create_task(self._close_warm_if_idle_on_loop())

        self._idle_handle = loop.call_later(max(0.05, float(delay)), _on_idle_timeout)

    async def _close_warm_if_idle_on_loop(self) -> None:
        ws = self._warm_ws
        if ws is None:
            self._set_warm_ready(False)
            return
        now = time.monotonic()
        if now + 1e-3 < self._warm_deadline:
            self._schedule_idle_timer_on_loop(self._warm_deadline - now)
            return
        self._warm_ws = None
        self._warm_opened_at = 0.0
        self._warm_last_used_at = 0.0
        self._warm_deadline = 0.0
        self._cancel_idle_timer_on_loop()
        self._set_warm_ready(False)
        self._inc_stat("idle_closes")
        await self._safe_close_ws(ws)

    async def _drop_warm_on_loop(self) -> None:
        self._cancel_idle_timer_on_loop()
        task = self._warm_task
        self._warm_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except BaseException:
                pass
        ws = self._warm_ws
        self._warm_ws = None
        self._warm_opened_at = 0.0
        self._warm_last_used_at = 0.0
        self._warm_deadline = 0.0
        self._set_warm_ready(False)
        await self._safe_close_ws(ws)

    async def _close_session_on_loop(self) -> None:
        session = self._session
        self._session = None
        if session is not None:
            try:
                if not session.closed:
                    await session.close()
            except Exception:
                pass

    async def _shutdown_on_loop(self) -> None:
        await self._drop_warm_on_loop()
        await self._close_session_on_loop()

    async def _warm_session_on_loop(self) -> bool:
        if self._closed:
            return False
        try:
            session = await self._ensure_session_on_loop(self._session_family)
            return bool(session is not None and not session.closed)
        except Exception:
            return False

    async def _ensure_session_on_loop(self, family: int):
        import aiohttp
        if self._session is not None and not self._session.closed:
            if self._session_family == family:
                return self._session
            await self._close_session_on_loop()
        connector = aiohttp.TCPConnector(
            family=family,
            ttl_dns_cache=600,
            keepalive_timeout=45,
            enable_cleanup_closed=True,
        )
        timeout = aiohttp.ClientTimeout(
            total=None,
            connect=None,
            sock_connect=10,
            sock_read=60,
        )
        self._session = aiohttp.ClientSession(
            connector=connector,
            trust_env=True,
            timeout=timeout,
        )
        self._session_family = family
        return self._session

    def _build_ws_url(self, comm_mod) -> str:
        base = self._wss_url_override
        if not base:
            base = getattr(comm_mod, "WSS_URL", None)
        if not base:
            from edge_tts.constants import WSS_URL
            base = WSS_URL
        sep = "&" if "?" in base else "?"
        return (
            f"{base}{sep}ConnectionId={comm_mod.connect_id()}"
            f"&Sec-MS-GEC={comm_mod.DRM.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={comm_mod.SEC_MS_GEC_VERSION}"
        )

    async def _open_ws_on_loop(self):
        import aiohttp
        from edge_tts import communicate as comm_mod

        drm_retried = False
        while True:
            url = self._build_ws_url(comm_mod)
            ssl_ctx = getattr(comm_mod, "_SSL_CTX", None) if url.lower().startswith("wss://") else None
            headers = comm_mod.DRM.headers_with_muid(comm_mod.WSS_HEADERS)
            families = (self._session_family, 0) if self._session_family == socket.AF_INET else (0,)
            ws = None
            last_conn_exc: BaseException | None = None
            retry_drm = False
            for fam in families:
                session = await self._ensure_session_on_loop(fam)
                try:
                    ws = await session.ws_connect(
                        url,
                        compress=15,
                        headers=headers,
                        ssl=ssl_ctx,
                    )
                    break
                except aiohttp.ClientResponseError as exc:
                    if exc.status == 403 and not drm_retried:
                        drm_retried = True
                        retry_drm = True
                        self._inc_stat("drm_retries")
                        comm_mod.DRM.handle_client_response_error(exc)
                        break
                    raise
                except (aiohttp.ClientConnectorError, OSError) as exc:
                    last_conn_exc = exc
                    if fam == socket.AF_INET:
                        self._inc_stat("family_fallbacks")
                        await self._close_session_on_loop()
                        self._session_family = 0
                        continue
                    raise
            if ws is None:
                if retry_drm:
                    continue
                if last_conn_exc is not None:
                    raise last_conn_exc
                raise RuntimeError("ws_connect_failed")

            self._inc_stat("connects")
            return ws, time.monotonic()

    @staticmethod
    async def _send_speech_config_on_loop(ws, comm_mod) -> None:
        await ws.send_str(
            f"X-Timestamp:{comm_mod.date_to_string()}\r\n"
            "Content-Type:application/json; charset=utf-8\r\n"
            "Path:speech.config\r\n\r\n"
            '{"context":{"synthesis":{"audio":{"metadataoptions":{'
            '"sentenceBoundaryEnabled":"true","wordBoundaryEnabled":"false"'
            "},"
            '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"'
            "}}}}\r\n"
        )

    async def _warm_on_loop(self) -> bool:
        import asyncio
        if self._closed:
            return False
        now = time.monotonic()
        if self._warm_ws is not None:
            if not self._warm_ws.closed and now < self._warm_deadline:
                self._set_warm_ready(True)
                return True
            await self._drop_warm_on_loop()
        if self._warm_task is not None and not self._warm_task.done():
            try:
                return bool(await asyncio.shield(self._warm_task))
            except Exception:
                return False

        async def _do_warm() -> bool:
            try:
                ws, opened_at = await self._open_ws_on_loop()
            except Exception:
                return False
            if self._closed or self._warm_ws is not None:
                await self._safe_close_ws(ws)
                return bool(self._warm_ws is not None and not self._warm_ws.closed)
            self._warm_ws = ws
            self._warm_opened_at = opened_at
            self._warm_last_used_at = opened_at
            self._warm_deadline = opened_at + self._idle_ttl_s
            self._set_warm_ready(True)
            self._schedule_idle_timer_on_loop(self._idle_ttl_s)
            return True

        task = self._loop.create_task(_do_warm())
        self._warm_task = task
        try:
            return bool(await asyncio.shield(task))
        finally:
            if self._warm_task is task and task.done():
                self._warm_task = None

    async def _take_warm_on_loop(self):
        ws = self._warm_ws
        if ws is None:
            return None, 0.0
        self._warm_ws = None
        opened_at = self._warm_opened_at
        deadline = self._warm_deadline
        self._warm_opened_at = 0.0
        self._warm_last_used_at = 0.0
        self._warm_deadline = 0.0
        self._cancel_idle_timer_on_loop()
        self._set_warm_ready(False)
        if ws.closed or time.monotonic() >= deadline:
            await self._safe_close_ws(ws)
            return None, 0.0
        return ws, opened_at

    async def _acquire_ws_on_loop(self):
        import asyncio
        ws, opened_at = await self._take_warm_on_loop()
        if ws is not None:
            self._inc_stat("warm_hits")
            return ws, opened_at, True
        if self._warm_task is not None and not self._warm_task.done():
            try:
                await asyncio.shield(self._warm_task)
            except Exception:
                pass
            ws, opened_at = await self._take_warm_on_loop()
            if ws is not None:
                self._inc_stat("warm_hits")
                return ws, opened_at, True
        ws, opened_at = await self._open_ws_on_loop()
        return ws, opened_at, False

    async def stream_chunks_on_loop(
        self,
        rendered_text: str,
        *,
        speed: int,
        on_audio,
        should_stop,
        timeout_s: float = 20.0,
        connect_timeout_s: float = _EDGE_CONNECT_TIMEOUT_S,
        first_audio_after_ssml_s: float = _EDGE_FIRST_AUDIO_AFTER_SSML_S,
        phase1_deadline_s: float = _EDGE_PHASE1_DEADLINE_S,
        first_chunk_timeout_s: float | None = None,
    ) -> None:
        import asyncio
        import aiohttp
        from xml.sax.saxutils import escape
        from edge_tts import communicate as comm_mod
        from edge_tts.exceptions import (
            NoAudioReceived,
            UnexpectedResponse,
            UnknownResponse,
            WebSocketError,
        )

        tts_config = comm_mod.TTSConfig(
            _EDGE_VOICE,
            rate=f"{int(speed) - 100:+d}%",
            volume="+0%",
            pitch="+0Hz",
            boundary="SentenceBoundary",
        )
        texts = list(
            comm_mod.split_text_by_byte_length(
                escape(comm_mod.remove_incompatible_characters(rendered_text)),
                4096,
            )
        )
        if not texts:
            raise NoAudioReceived("Empty text after sanitization.")

        conn_limit = max(0.05, float(connect_timeout_s))
        ssml_audio_limit = max(
            0.05,
            float(first_chunk_timeout_s if first_chunk_timeout_s is not None else first_audio_after_ssml_s),
        )
        phase1_deadline = time.monotonic() + max(0.05, float(phase1_deadline_s))
        got_any_audio = False

        async with asyncio.timeout(timeout_s):
            for idx, partial_text in enumerate(texts):
                if should_stop():
                    return
                if idx == 0:
                    conn_rem = min(conn_limit, phase1_deadline - time.monotonic())
                    if conn_rem <= 0.0:
                        raise TimeoutError("edge_connect_timeout")
                    ws, _opened_at, from_warm = await asyncio.wait_for(
                        self._acquire_ws_on_loop(),
                        timeout=conn_rem,
                    )
                else:
                    ws, _opened_at = await self._open_ws_on_loop()
                    from_warm = False
                try:
                    audio_for_chunk = False
                    while True:
                        if should_stop():
                            return
                        ssml_frame = comm_mod.ssml_headers_plus_data(
                            comm_mod.connect_id(),
                            comm_mod.date_to_string(),
                            comm_mod.mkssml(tts_config, partial_text),
                        )
                        audio_deadline = min(phase1_deadline, time.monotonic() + ssml_audio_limit)
                        try:
                            if not got_any_audio:
                                rem = audio_deadline - time.monotonic()
                                if rem <= 0.0:
                                    raise TimeoutError("edge_first_chunk_timeout")
                                await asyncio.wait_for(
                                    self._send_speech_config_on_loop(ws, comm_mod),
                                    timeout=rem,
                                )
                                rem = audio_deadline - time.monotonic()
                                if rem <= 0.0:
                                    raise TimeoutError("edge_first_chunk_timeout")
                                await asyncio.wait_for(ws.send_str(ssml_frame), timeout=rem)
                                audio_deadline = min(phase1_deadline, time.monotonic() + ssml_audio_limit)
                            else:
                                await self._send_speech_config_on_loop(ws, comm_mod)
                                await ws.send_str(ssml_frame)
                            while True:
                                if should_stop():
                                    return
                                if not got_any_audio:
                                    rem = audio_deadline - time.monotonic()
                                    if rem <= 0.0:
                                        raise TimeoutError("edge_first_chunk_timeout")
                                    received = await asyncio.wait_for(ws.receive(), timeout=rem)
                                else:
                                    received = await ws.receive()
                                if should_stop():
                                    return
                                if received.type == aiohttp.WSMsgType.TEXT:
                                    encoded = received.data.encode("utf-8")
                                    sep_idx = encoded.find(b"\r\n\r\n")
                                    if sep_idx < 0:
                                        continue
                                    params, _ = comm_mod.get_headers_and_data(encoded, sep_idx)
                                    path = params.get(b"Path")
                                    if path == b"turn.end":
                                        break
                                    if path not in (b"response", b"turn.start", b"audio.metadata"):
                                        raise UnknownResponse("Unknown path received")
                                elif received.type == aiohttp.WSMsgType.BINARY:
                                    raw = received.data
                                    if len(raw) < 2:
                                        raise UnexpectedResponse("Binary message missing header length.")
                                    header_len = int.from_bytes(raw[:2], "big")
                                    if header_len > len(raw):
                                        raise UnexpectedResponse("Binary header length exceeds payload.")
                                    params, payload = comm_mod.get_headers_and_data(raw, header_len)
                                    if params.get(b"Path") != b"audio":
                                        raise UnexpectedResponse("Binary message path is not audio.")
                                    ctype = params.get(b"Content-Type")
                                    if ctype not in (b"audio/mpeg", None):
                                        raise UnexpectedResponse("Unexpected binary Content-Type.")
                                    if ctype is None:
                                        if len(payload) == 0:
                                            continue
                                        raise UnexpectedResponse("Unexpected data without Content-Type.")
                                    if len(payload) == 0:
                                        raise UnexpectedResponse("Empty audio payload.")
                                    audio_for_chunk = True
                                    got_any_audio = True
                                    on_audio(payload)
                                elif received.type == aiohttp.WSMsgType.ERROR:
                                    raise WebSocketError(received.data or "Unknown error")
                                elif received.type in (
                                    aiohttp.WSMsgType.CLOSE,
                                    aiohttp.WSMsgType.CLOSED,
                                    aiohttp.WSMsgType.CLOSING,
                                ):
                                    break
                            if not audio_for_chunk:
                                if should_stop():
                                    return
                                raise NoAudioReceived("No audio was received from Edge TTS.")
                        except Exception as exc:
                            if (
                                from_warm
                                and not audio_for_chunk
                                and not should_stop()
                                and str(exc) not in ("edge_first_chunk_timeout", "edge_connect_timeout")
                            ):
                                conn_rem = min(conn_limit, phase1_deadline - time.monotonic())
                                if conn_rem > 0.25:
                                    self._inc_stat("warm_retries")
                                    await self._safe_close_ws(ws)
                                    ws = None
                                    ws, _opened_at = await asyncio.wait_for(
                                        self._open_ws_on_loop(),
                                        timeout=conn_rem,
                                    )
                                    from_warm = False
                                    continue
                            raise
                        break
                finally:
                    await self._safe_close_ws(ws)


def _play_mp3_mediaplayer(output: Path, cancel) -> bool:
    """Fallback MP3 playback via supervised WindowsPowerShell + WPF System.Windows.Media.MediaPlayer."""
    if cancel is not None and cancel.is_set():
        return False
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    exe = str(shell) if shell.is_file() else "powershell.exe"
    encoded = base64.b64encode(_MEDIAPLAYER_SCRIPT.encode("utf-16le")).decode("ascii")
    args = [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", encoded]
    payload = json.dumps({"path": str(output)}, ensure_ascii=False).encode("utf-8")
    with playback(cancel):
        child = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            if child.stdin is not None:
                try:
                    child.stdin.write(payload)
                except OSError:
                    pass
                finally:
                    try:
                        child.stdin.close()
                    except OSError:
                        pass
            deadline = time.monotonic() + 62.0
            while child.poll() is None:
                if cancel is not None and cancel.is_set():
                    child.kill()
                    child.wait()
                    return False
                if time.monotonic() >= deadline:
                    child.kill()
                    child.wait()
                    return False
                if cancel is not None:
                    cancel.wait(0.05)
                else:
                    time.sleep(0.05)
            if cancel is not None and cancel.is_set():
                return False
            check(child.returncode == 0, "mediaplayer_failed")
            return True
        finally:
            if child.poll() is None:
                try:
                    child.kill()
                except OSError:
                    pass
                try:
                    child.wait()
                except OSError:
                    pass


def sanitize_for_cloud_tts(text: str, skill: str | None = None) -> str:
    """Prevent IPv4/IPv6 addresses from ever being sent to cloud TTS providers."""
    if skill == "SHOW_IP":
        return _CLOUD_IP_PLACEHOLDER
    if not isinstance(text, str) or not text:
        return text
    if _IPV4_RE.search(text) or _contains_ipv6(text):
        return _CLOUD_IP_PLACEHOLDER
    return text


class AudioRun(threading.Event):
    """Cancellation belongs to one worker. A request is not a release receipt."""
    def __init__(self,kind,monitor=False):
        super().__init__()
        self.kind = kind
        self.activity = Activity()
        self.monitor = AudioRun("monitor") if monitor else None
        self.gate = threading.Lock()
        self.released = threading.Event()
        self.requested = self.clean = False
        # The owner may forbid the next input independently of the stream receipt.
        self.retire_input = False
        self.fault = None
        self.level = 0.0
        self.db_fs = -60.0
        self.speech_level = 0.0
        self.speech_db_fs = -60.0

    def set_level(self,level,db_fs):
        if self.is_set() or self.released.is_set():
            self.level,self.db_fs = 0.0,-60.0
            return
        self.level,self.db_fs = float(level),float(db_fs)

    def set_speech_level(self,level,db_fs):
        if self.is_set() or self.released.is_set():
            self.speech_level,self.speech_db_fs = 0.0,-60.0
            return
        self.speech_level,self.speech_db_fs = float(level),float(db_fs)

    def available(self):
        return not self.is_set() and not self.released.is_set()

    def set(self):
        with self.gate:
            self.level,self.db_fs = 0.0,-60.0
            self.speech_level,self.speech_db_fs = 0.0,-60.0
            if self.monitor:
                self.monitor.set()
            super().set()

    def request(self,claim):
        with self.gate:
            if self.available() and claim():
                self.level,self.db_fs = 0.0,-60.0
                self.speech_level,self.speech_db_fs = 0.0,-60.0
                self.requested = True
                super().set()

    def finish(self,cancelled):
        with self.gate:
            self.level,self.db_fs = 0.0,-60.0
            self.speech_level,self.speech_db_fs = 0.0,-60.0
            if self.monitor:
                self.monitor.level,self.monitor.db_fs = 0.0,-60.0
                self.monitor.speech_level,self.monitor.speech_db_fs = 0.0,-60.0
            self.clean = self.requested and cancelled
            self.released.set()

    def verify(self):
        return self.released.wait(5) and self.clean


def _synthesize(args,payload,timeout,cancel,cwd=None):
    """Own and reap one direct child. Never search for or stop a process by name."""
    if cancel is not None and cancel.is_set():
        return None
    with subprocess.Popen(args,cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW) as child:
        finished = threading.Event()
        def supervise():
            while not finished.wait(.025):
                if cancel.is_set():
                    if child.poll() is None:
                        child.kill()
                    return
        watcher = None
        try:
            if cancel is not None:
                watcher = threading.Thread(target=supervise,daemon=True)
                watcher.start()
            output,_ = child.communicate(payload,timeout=timeout)
        except BaseException:
            if child.poll() is None:
                child.kill()
            child.communicate()
            raise
        finally:
            finished.set()
            if watcher and watcher.ident is not None:
                watcher.join()
        if cancel is not None and cancel.is_set():
            return None
        check(child.returncode==0,"synthesis_failed")
        return output


def pcm_level(block: bytes) -> tuple[float, float]:
    """Pure 16-bit little-endian PCM RMS level (0.0..1.0, dBFS in -60.0..0.0). No audio devices."""
    if not block or len(block) < 2:
        return (0.0, -60.0)
    even_len = len(block) & ~1
    if even_len < 2:
        return (0.0, -60.0)
    samples = memoryview(block)[:even_len].cast("h")
    n = len(samples)
    if n == 0:
        return (0.0, -60.0)
    sq_sum = sum(x * x for x in samples)
    if sq_sum <= 0:
        return (0.0, -60.0)
    rms = math.sqrt(sq_sum / n) / 32768.0
    if rms <= 1e-3:
        return (0.0, -60.0)
    db_fs = min(0.0, max(-60.0, 20.0 * math.log10(rms)))
    if db_fs <= -60.0:
        return (0.0, -60.0)
    norm = min(1.0, max(0.0, (db_fs + 60.0) / 57.0))
    return (norm, db_fs)


def waveform(data):
    """Validate the exact PCM contract before opening an output device."""
    import array
    check(44<len(data)<=16777216 and data.startswith(b"RIFF"),"synthesis")
    with wave.open(io.BytesIO(data),"rb") as wav:
        n,rate = wav.getnframes(),wav.getframerate()
        check(wav.getsampwidth()==2 and wav.getnchannels()==1 and wav.getcomptype()=="NONE"
              and 8000<=rate<=48000 and 0<n<=rate*180,"pcm")
        frames = wav.readframes(n)
        check(len(frames)==n*2,"truncated_speech")
        peak = max(map(abs,array.array("h",frames)))
        check(peak>0,"silent_speech")
        return dict(frames=n,rate=rate,peak=peak)


def input_devices():
    import sounddevice as sd
    systems = sd.query_hostapis()
    return [(i,d["name"]+" · "+systems[d["hostapi"]]["name"]) for i,d in enumerate(sd.query_devices())
            if d["max_input_channels"]>0]


def resolve(name):
    if not name:
        import sounddevice as sd
        return sd.query_devices(kind="input")["index"]
    ids = [index for index,title in input_devices() if title==name]
    check(len(ids)==1,"missing_or_ambiguous_device")
    return ids[0]


def input_binding(name):
    """Pin PortAudio and the Windows multimedia default, including default-device aliases."""
    import comtypes
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()
    try:
        index = resolve(name)
        return index,AudioUtilities.GetMicrophone().GetId()
    finally:
        comtypes.CoUninitialize()


class CaptureLimit:
    """One bounded turn. Activity can buy time, never an interpretation."""
    def __init__(self,seconds,extend=False,*,max_seconds=9):
        from collections import deque
        cap = 18 if max_seconds == 18 else 9
        check(seconds is None or 0<seconds<=cap,"duration")
        self.max_seconds = cap
        self.seconds = seconds or float("inf")
        self.remaining = int(seconds*32000) if seconds else float("inf")
        self.activity = deque(maxlen=20) if extend and self.seconds<cap else None

    def take(self,data,elapsed):
        if not self.remaining or elapsed>=self.seconds:
            self.remaining = 0
            return b""
        if self.activity is not None:
            # At least two 50 ms blocks above about -46 dBFS in the last second.
            samples = memoryview(data).cast("h")
            self.activity.append(sum(x*x for x in samples)>=len(samples)*160**2)
            if (self.remaining<=len(data) or elapsed>=self.seconds-.1) and sum(self.activity)>=2:
                self.remaining += int((self.max_seconds-self.seconds)*32000)
                self.seconds = self.max_seconds
                self.activity = None
        piece = data if self.remaining>=len(data) else data[:self.remaining]
        self.remaining -= len(piece)
        return piece


@contextmanager
def device_stream(stream,*,cancel=None):
    # sounddevice's context manager ignores errors from Pa_CloseStream.
    # Closing discards remaining input. Output must drain or abort explicitly.
    activity = getattr(cancel,"activity",None)
    started = False
    try:
        # Opening the input can block while the owner revokes listening.
        check(cancel is None or not cancel.is_set(),"cancelled")
        stream.start()
        started = True
        if activity:
            activity.mic = {"address":Mic.ADDRESS,"monitor":Mic.INTERRUPT}.get(cancel.kind,Mic.COMMAND)
        yield stream
    finally:
        if cancel is not None:
            setter = getattr(cancel,"set_level",None)
            if setter:
                setter(0.0,-60.0)
            else:
                cancel.level,cancel.db_fs = 0.0,-60.0
        if activity:
            activity.mic = Mic.CLOSING
        try:
            stream.close(ignore_errors=False)
        except BaseException:
            if activity:
                activity.mic = Mic.UNKNOWN
            raise
        if activity:
            activity.mic = Mic.OFF if started or cancel.is_set() else Mic.ERROR


@contextmanager
def playback(cancel):
    activity = getattr(cancel,"activity",None)
    if activity:
        activity.playing = True
    try:
        yield
    finally:
        if cancel is not None:
            setter = getattr(cancel,"set_speech_level",None)
            if setter:
                setter(0.0,-60.0)
        if activity:
            activity.playing = False


def blocks(seconds,cancel,device=None,*,extend=False,max_seconds=9):
    import sounddevice as sd
    limit = CaptureLimit(seconds,extend,max_seconds=max_seconds)
    is_continuous_address = bool(
        getattr(cancel,"relaxed_audio",False) and getattr(cancel,"kind","")=="address"
    )
    is_relaxed = (
        is_continuous_address
        or getattr(cancel,"kind","")=="monitor"
        or int(max_seconds)>9
        or bool(getattr(cancel,"relaxed_audio",False))
    )
    chunks = queue.Queue(maxsize=160 if is_continuous_address else (80 if is_relaxed else 20))
    stale_limit = 8.0 if is_continuous_address else (2.5 if is_relaxed else 0.7)
    overflow = threading.Event()
    finished = threading.Event()
    def feed(data,frames,timing,status):
        if cancel.is_set():
            raise sd.CallbackStop()
        if is_continuous_address:
            if frames!=800 or len(data)!=1600:
                overflow.set()
                raise sd.CallbackAbort()
            if chunks.full():
                try:
                    chunks.get_nowait()
                except queue.Empty:
                    pass
        elif chunks.full() or status or frames!=800 or len(data)!=1600:
            overflow.set()
            raise sd.CallbackAbort()
        at = time.monotonic()
        piece = limit.take(bytes(data),at-started)
        if piece:
            try:
                chunks.put_nowait((at,piece))
            except queue.Full:
                if not is_continuous_address:
                    overflow.set()
                    raise sd.CallbackAbort()
        if not limit.remaining:
            finished.set()
            raise sd.CallbackStop()
    check(not cancel.is_set(),"cancelled")
    size = 0
    activity = getattr(cancel,"activity",None)
    if activity:
        activity.mic = Mic.OPENING
    try:
        source = sd.RawInputStream(device=device,samplerate=16000,channels=1,dtype="int16",
                                   blocksize=800,callback=feed)
    except Exception:
        if activity:
            activity.mic = Mic.ERROR
        raise
    started = last = time.monotonic()
    with device_stream(source,cancel=cancel):
        try:
            while not finished.is_set() or not chunks.empty():
                check(not cancel.is_set(),"cancelled")
                try:
                    at,block = chunks.get(timeout=0.05)
                except queue.Empty:
                    check(not overflow.is_set() and time.monotonic()-last<1,"input_stalled")
                    if time.monotonic()-started>=limit.seconds:
                        break
                    continue
                last = time.monotonic()
                check(not cancel.is_set() and last-at<stale_limit,"stale_audio")
                check(not overflow.is_set(),"input_overrun")
                size += len(block)
                if cancel is not None:
                    lvl,db = pcm_level(block)
                    setter = getattr(cancel,"set_level",None)
                    if setter:
                        setter(lvl,db)
                    else:
                        cancel.level,cancel.db_fs = lvl,db
                yield block
        finally:
            check(not overflow.is_set(),"input_overrun")
    check(size>=3200,"no_input")


def close_input(chunks,cancel):
    # The optional secondary decoder may take seconds. Never wait with the input open.
    close = getattr(chunks,"close",None)
    if close:
        close()
    check(cancel is None or not cancel.is_set(),"cancelled")


_DEFAULT_BLOCKS_FN = blocks


class _DictationAudioSession:
    """Continuous 16kHz PCM16 WASAPI stream kept open across consecutive free-dictation hear() turns.

    Eliminates the ~370-500 ms blind window between utterances while strictly enforcing R40:
    mic level resets to (0.0, -60.0) and activity.mic becomes Mic.OFF immediately when a turn detaches,
    and the underlying stream closes immediately on cancel, stop command, explicit close, device change,
    or a 1.2 s idle watchdog between turns.
    """

    def __init__(self, binding: tuple, *, idle_timeout_s: float = 1.2, max_queue_blocks: int = 40) -> None:
        import sounddevice as sd

        self.binding = binding
        self._sd = sd
        self._idle_timeout_s = float(idle_timeout_s)
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._ring: deque[tuple[float, bytes]] = deque(maxlen=max(8, int(max_queue_blocks)))
        self._active_cancel = None
        self._closed = False
        self._overflow = False
        self._last_audio_at: float = time.monotonic()
        self._idle_timer: threading.Timer | None = None
        self._stream = sd.RawInputStream(
            device=binding[0],
            samplerate=16000,
            channels=1,
            dtype="int16",
            blocksize=800,
            callback=self._on_audio,
        )
        self._stream.start()

    @property
    def is_closed(self) -> bool:
        with self._lock:
            return self._closed

    def _on_audio(self, data, frames, timing, status) -> None:
        if status or frames != 800 or len(data) != 1600:
            with self._cond:
                self._overflow = True
                self._cond.notify_all()
            raise self._sd.CallbackAbort()
        payload = bytes(data)
        now = time.monotonic()
        with self._cond:
            if self._closed:
                raise self._sd.CallbackStop()
            cancel = self._active_cancel
            if cancel is not None and cancel.is_set():
                raise self._sd.CallbackStop()
            self._ring.append((now, payload))
            self._last_audio_at = now
            self._cond.notify()

    def _cancel_idle_timer_locked(self) -> None:
        timer = self._idle_timer
        self._idle_timer = None
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass

    def _arm_idle_timer_locked(self) -> None:
        self._cancel_idle_timer_locked()
        if self._closed or self._idle_timeout_s <= 0.0:
            return
        timer = threading.Timer(self._idle_timeout_s, self.close)
        timer.daemon = True
        self._idle_timer = timer
        timer.start()

    def arm_idle_watchdog(self) -> None:
        """Arm the post-turn idle watchdog after hear() finishes decoding the utterance."""
        with self._cond:
            if not self._closed:
                self._arm_idle_timer_locked()

    @staticmethod
    def _reset_cancel_mic(cancel) -> None:
        if cancel is None:
            return
        setter = getattr(cancel, "set_level", None)
        if setter:
            try:
                setter(0.0, -60.0)
            except Exception:
                pass
        else:
            try:
                cancel.level, cancel.db_fs = 0.0, -60.0
            except Exception:
                pass
        act = getattr(cancel, "activity", None)
        if act is not None:
            try:
                if act.mic != Mic.ERROR:
                    act.mic = Mic.OFF
            except Exception:
                pass

    def iter_blocks(self, cancel, *, max_seconds: float = 18.0):
        check(cancel is None or not cancel.is_set(), "cancelled")
        with self._cond:
            check(not self._closed, "changed")
            self._cancel_idle_timer_locked()
            self._active_cancel = cancel
            act = getattr(cancel, "activity", None) if cancel is not None else None
            if act is not None:
                try:
                    act.mic = Mic.COMMAND
                except Exception:
                    pass
        now0 = time.monotonic()
        deadline = now0 + max(1.0, float(max_seconds))
        last_rx = now0
        should_close_stream = False
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    should_close_stream = True
                    check(False, "cancelled")
                now = time.monotonic()
                if now >= deadline:
                    break
                with self._cond:
                    if self._closed:
                        break
                    if self._overflow:
                        should_close_stream = True
                        overrun = True
                    else:
                        overrun = False
                    if not overrun:
                        if not self._ring:
                            last_seen = max(last_rx, self._last_audio_at)
                            if (now - last_seen) >= 1.2:
                                should_close_stream = True
                                stalled = True
                            else:
                                stalled = False
                                wait_s = min(0.05, max(0.005, deadline - now))
                                self._cond.wait(timeout=wait_s)
                                continue
                        else:
                            stalled = False
                            _at, block = self._ring.popleft()
                            last_rx = time.monotonic()
                if overrun:
                    check(False, "input_overrun")
                if stalled:
                    check(False, "input_stalled")
                if cancel is not None:
                    lvl, db = pcm_level(block)
                    setter = getattr(cancel, "set_level", None)
                    if setter:
                        setter(lvl, db)
                    else:
                        cancel.level, cancel.db_fs = lvl, db
                yield block
        finally:
            if cancel is not None and cancel.is_set():
                should_close_stream = True
            self._reset_cancel_mic(cancel)
            with self._cond:
                if self._active_cancel is cancel:
                    self._active_cancel = None
                need_close = bool(should_close_stream)
            if need_close:
                self.close()

    def close(self) -> None:
        with self._cond:
            self._cancel_idle_timer_locked()
            if self._closed:
                return
            self._closed = True
            cancel = self._active_cancel
            self._active_cancel = None
            stream = self._stream
            self._stream = None
            self._ring.clear()
            self._cond.notify_all()
        close_err: Exception | None = None
        if stream is not None:
            try:
                stream.close(ignore_errors=False)
            except Exception as exc:
                close_err = exc
        if close_err is not None:
            if cancel is not None:
                act = getattr(cancel, "activity", None)
                if act is not None:
                    try:
                        act.mic = Mic.UNKNOWN
                    except Exception:
                        pass
                setter = getattr(cancel, "set_level", None)
                if setter:
                    try:
                        setter(0.0, -60.0)
                    except Exception:
                        pass
                else:
                    try:
                        cancel.level, cancel.db_fs = 0.0, -60.0
                    except Exception:
                        pass
                raise close_err
            raise close_err
        self._reset_cancel_mic(cancel)


def _should_use_dictation_audio_session() -> bool:
    if blocks is not _DEFAULT_BLOCKS_FN:
        return False
    try:
        import sounddevice as sd

        cls = sd.RawInputStream
        if hasattr(cls, "_mock_name"):
            return False
        mod = str(getattr(cls, "__module__", "") or "")
        if mod.startswith("unittest.mock"):
            return False
        return True
    except Exception:
        return False


def _is_dictation_exit_command(text: str) -> bool:
    if not text:
        return False
    try:
        from .language import dictated
        from .nlu.stt_local_v2 import normalize_dictation_control_v2

        norm = normalize_dictation_control_v2(text)
        cand = norm if norm is not None else text.strip(" .,:;!?…—–-«»\"'„“").lower().replace("ё", "е")
        if not cand:
            return False
        return dictated(cand).skill in ("DICTATION_MODE_OFF", "STOP_LISTEN", "STOP_TALKING")
    except Exception:
        return False


def capture(seconds,cancel,device=None):
    return b"".join(blocks(seconds,cancel,device))


class _DictationLiveStreamer:
    """Single-slot latest-only background partial STT worker for non-blocking live dictation 3.0."""

    def __init__(self, stt_eng, *, utt_seq: int, cancel, publish_fn) -> None:
        self._stt_eng = stt_eng
        self._utt_seq = int(utt_seq)
        self._cancel = cancel
        self._publish_fn = publish_fn
        self._cond = threading.Condition()
        self._latest: tuple[bytes, int] | None = None
        self._stopping = False
        self._prev_raw = ""
        self._last_published = ""
        self._tick_seq = 0
        self._thread = threading.Thread(
            target=self._run,
            name=f"skynet-dictation-stream-{self._utt_seq}",
            daemon=True,
        )
        self._thread.start()

    def submit(self, pcm_bytes: bytes, trailing_silence_blocks: int) -> None:
        with self._cond:
            if self._stopping:
                return
            self._latest = (pcm_bytes, int(trailing_silence_blocks))
            self._cond.notify()

    def stop_and_drain(self, timeout_s: float = 0.18) -> int:
        with self._cond:
            self._stopping = True
            self._latest = None
            self._cond.notify_all()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=max(0.05, float(timeout_s)))
        return self._tick_seq

    def _run(self) -> None:
        from .nlu.stt_local_v2 import stabilize_streaming_dictation_v2

        while True:
            with self._cond:
                while self._latest is None and not self._stopping:
                    self._cond.wait(timeout=0.1)
                if self._stopping:
                    return
                item = self._latest
                self._latest = None
            if item is None:
                continue
            pcm_bytes, trail_sil = item
            try:
                if self._cancel is not None and self._cancel.is_set():
                    return
                if hasattr(self._stt_eng, "transcribe_dictation_pcm16"):
                    try:
                        res = self._stt_eng.transcribe_dictation_pcm16(
                            pcm_bytes,
                            beam_size=1,
                            cancel=self._cancel,
                        )
                    except TypeError:
                        res = self._stt_eng.transcribe_dictation_pcm16(pcm_bytes, cancel=self._cancel)
                else:
                    try:
                        res = self._stt_eng.transcribe_pcm16(
                            pcm_bytes,
                            beam_size=1,
                            cancel=self._cancel,
                        )
                    except TypeError:
                        res = self._stt_eng.transcribe_pcm16(pcm_bytes, cancel=self._cancel)
                with self._cond:
                    if self._stopping:
                        return
                if res is None:
                    continue
                raw_txt = str(res.text or "").strip()
                if not raw_txt:
                    continue
                stable = stabilize_streaming_dictation_v2(
                    raw_txt,
                    self._prev_raw,
                    trailing_silence_blocks=trail_sil,
                    is_final=False,
                )
                self._prev_raw = raw_txt
                if not stable and not self._last_published:
                    continue
                with self._cond:
                    if self._stopping:
                        return
                    self._tick_seq += 1
                    t_seq = self._tick_seq
                self._last_published = stable
                self._publish_fn(self._utt_seq, t_seq, stable, float(res.decode_ms))
            except Exception:
                continue


class Speech:
    def __init__(self,assets):
        self.assets = assets
        self.model = self.name = None
        self.secondary = Decoder(assets)
        self._edge_cache = _EdgeTtsCache()
        self._edge_warm = _EdgeWarmClient()
        self._prewarm_lock = threading.Lock()
        self._prewarm_stop: threading.Event | None = None
        self._prewarm_thread: threading.Thread | None = None
        self._prewarm_target: tuple[int, str | None] | None = None
        self._edge_circuit_lock = threading.Lock()
        self._edge_circuit_until: float = 0.0
        self._local_neural_mode: bool = False
        self._local_neural_lock = threading.Lock()
        self._local_neural = None
        self._local_stt_mode: str = "vosk_only"
        self._local_stt_profile_path: Path | None = None
        self._local_stt_lock = threading.Lock()
        self._local_stt = None
        self._gpu_idle_park_sec: int = 1200
        self._gpu_idle_park_initialized: bool = False
        self._hw_tier: int = 3
        self._hw_vram_total_mb: float = 0.0
        self._gpu_idle_rpc_lock = threading.Lock()
        self._gpu_park_lock = threading.Lock()
        self._gpu_parking = False
        self._live_streaming_dictation: bool = True
        self._dictation_active_provider = None
        self._live_dictation_lock = threading.Lock()
        self._live_dictation_utt_seq: int = 0
        self._live_dictation_latest: tuple[int, int, str, float] | None = None
        self._live_dictation_consumed: tuple[int, int] | None = None
        self._live_dictation_last_ticks: int = 0
        self._dictation_audio_lock = threading.Lock()
        self._dictation_audio_session: _DictationAudioSession | None = None

    def close_dictation_session(self) -> None:
        with self._dictation_audio_lock:
            sess = self._dictation_audio_session
            self._dictation_audio_session = None
        if sess is not None:
            sess.close()

    def set_live_streaming_dictation(self, enabled: bool) -> None:
        self._live_streaming_dictation = bool(enabled)

    def set_dictation_active_provider(self, provider) -> None:
        self._dictation_active_provider = provider if callable(provider) else None

    def _publish_live_dictation_partial(
        self, utt_seq: int, tick_seq: int, text: str, decode_ms: float
    ) -> None:
        with self._live_dictation_lock:
            if int(utt_seq) < self._live_dictation_utt_seq:
                return
            self._live_dictation_latest = (int(utt_seq), int(tick_seq), str(text), float(decode_ms))

    def poll_live_dictation_partial(self) -> tuple[int, int, str, float] | None:
        with self._live_dictation_lock:
            item = self._live_dictation_latest
            if item is None:
                return None
            key = (item[0], item[1])
            if self._live_dictation_consumed == key:
                return None
            self._live_dictation_consumed = key
            return item

    def clear_live_dictation_partial(self) -> None:
        with self._live_dictation_lock:
            self._live_dictation_latest = None

    def consume_live_dictation_ticks(self) -> int:
        with self._live_dictation_lock:
            val = self._live_dictation_last_ticks
            self._live_dictation_last_ticks = 0
            return val

    def set_local_neural_mode(self, enabled: bool) -> None:
        """Enable or disable 100% local ESpeech-Skynet neural TTS mode (blocks cloud Edge prewarm/sockets)."""
        flag = bool(enabled)
        self._local_neural_mode = flag
        if flag:
            self.stop_edge_prewarm()
            self.drop_edge_warm()

    def local_neural_engine(self):
        with self._local_neural_lock:
            if self._local_neural is None:
                from .nlu.tts_local_v2 import LocalNeuralTtsEngine

                assets_root = getattr(self.assets, "root", None)
                self._local_neural = LocalNeuralTtsEngine(
                    assets_root=assets_root,
                    idle_park_sec=float(self._gpu_idle_park_sec),
                )
            return self._local_neural

    def close_local_neural(self) -> None:
        with self._local_neural_lock:
            eng = self._local_neural
            self._local_neural = None
        if eng is not None:
            was_gpu = False
            try:
                was_gpu = bool(eng.is_gpu_active())
                eng.close()
            except Exception:
                pass
            if was_gpu:
                trace_log("[GPU / ПАМЯТЬ]", "демон ESpeech TTS выгружен -> 0.0 MiB VRAM")

    def set_local_stt_mode(self, mode: str, *, profile_path: Path | None = None) -> None:
        """Configure Cascade 2 local neural STT mode (`auto_hybrid`, `whisper_gpu`, `parakeet_cpu`, `vosk_only`)."""
        from .nlu.tts_local_v2 import DEFAULT_STT_ENGINE, VALID_STT_ENGINES

        norm = str(mode or DEFAULT_STT_ENGINE).strip().lower()
        if norm not in VALID_STT_ENGINES:
            norm = DEFAULT_STT_ENGINE
        with self._local_stt_lock:
            self._local_stt_mode = norm
            if profile_path is not None:
                self._local_stt_profile_path = Path(profile_path)
            eng = self._local_stt
        if eng is not None:
            try:
                eng.set_mode(norm, profile_path=profile_path)
            except Exception:
                pass

    def set_hardware_vram_profile(self, tier: int, vram_total_mb: float) -> None:
        self._hw_tier = int(tier)
        self._hw_vram_total_mb = max(0.0, float(vram_total_mb or 0.0))

    def evict_tts_before_stt_wake_if_needed(self) -> bool:
        """On Tier <= 2 cards (< 9 GiB VRAM), softly park idle TTS before cold Whisper GPU wake."""
        from .nlu.vram_governor_v2 import VramGovernorV2

        with self._local_neural_lock:
            tts_eng = self._local_neural
        if tts_eng is None:
            return False
        daemon = getattr(tts_eng, "daemon", None)
        if daemon is None or not daemon.is_running() or daemon.is_parked:
            return False
        peer_vram = float(daemon.current_vram_mib() or 0.0)
        if not VramGovernorV2.should_evict_peer_before_wake(
            self._hw_tier,
            self._hw_vram_total_mb,
            peer_vram,
        ):
            return False
        try:
            res = tts_eng.park()
            if isinstance(res, dict) and res.get("event") == "parked":
                trace_log("[GPU / ПАМЯТЬ]", "VramGovernorV2: мягкая парковка TTS перед пробуждением Whisper GPU")
                return True
            return False
        except Exception:
            return False

    def set_gpu_idle_park_sec(self, sec: int, *, async_rpc: bool = False) -> None:
        """Update VRAM idle auto-unload threshold live on running STT/TTS daemons without restart."""
        from .nlu.tts_local_v2 import DEFAULT_GPU_IDLE_PARK_SEC, VALID_GPU_IDLE_PARK_SECS
        from .nlu.vram_governor_v2 import DEFAULT_BATTERY_IDLE_CAP_SEC

        val = (
            sec
            if (type(sec) is int and (sec in VALID_GPU_IDLE_PARK_SECS or sec == DEFAULT_BATTERY_IDLE_CAP_SEC))
            else DEFAULT_GPU_IDLE_PARK_SEC
        )
        fval = float(val)
        with self._local_stt_lock:
            prev_val = self._gpu_idle_park_sec
            was_init = self._gpu_idle_park_initialized
            self._gpu_idle_park_sec = val
            self._gpu_idle_park_initialized = True
            stt_eng = self._local_stt
        with self._local_neural_lock:
            tts_eng = self._local_neural
        if was_init and prev_val != val:
            prev_lbl = "выкл" if prev_val == 0 else f"{prev_val} с"
            new_lbl = "выкл" if val == 0 else f"{val} с"
            trace_log("[GPU / ПАМЯТЬ]", f"таймер автопарковки VRAM изменён: {prev_lbl} -> {new_lbl}")

        # Immediately update created client thresholds without blocking Qt GUI (0 ms).
        if stt_eng is not None:
            whisper_client = getattr(stt_eng, "_whisper", None)
            if whisper_client is not None:
                lock = getattr(whisper_client, "_lock", None)
                if lock is not None:
                    with lock:
                        whisper_client._idle_exit_sec = fval
                else:
                    whisper_client._idle_exit_sec = fval
        if tts_eng is not None:
            tts_daemon = getattr(tts_eng, "daemon", None)
            if tts_daemon is not None:
                lock = getattr(tts_daemon, "_lock", None)
                if lock is not None:
                    with lock:
                        tts_daemon._idle_park_sec = fval
                else:
                    tts_daemon._idle_park_sec = fval

        def _dispatch_rpc() -> None:
            with self._gpu_idle_rpc_lock:
                with self._local_stt_lock:
                    latest = self._gpu_idle_park_sec
                    cur_stt = self._local_stt
                with self._local_neural_lock:
                    cur_tts = self._local_neural
                if cur_stt is not None and hasattr(cur_stt, "set_idle_park_sec"):
                    try:
                        cur_stt.set_idle_park_sec(latest)
                    except Exception:
                        pass
                if cur_tts is not None and hasattr(cur_tts, "set_idle_park_sec"):
                    try:
                        cur_tts.set_idle_park_sec(latest)
                    except Exception:
                        pass

        if not async_rpc:
            _dispatch_rpc()
            return

        stt_client = getattr(stt_eng, "_whisper", None) if stt_eng is not None else None
        tts_client = getattr(tts_eng, "daemon", None) if tts_eng is not None else None
        stt_need = bool(
            stt_eng is not None
            and hasattr(stt_eng, "set_idle_park_sec")
            and (stt_client is None or (hasattr(stt_client, "is_running") and stt_client.is_running()))
        )
        tts_need = bool(
            tts_eng is not None
            and hasattr(tts_eng, "set_idle_park_sec")
            and (tts_client is None or (hasattr(tts_client, "is_running") and tts_client.is_running()))
        )
        if stt_need or tts_need:
            threading.Thread(
                target=_dispatch_rpc,
                name="skynet-gpu-idle-rpc",
                daemon=True,
            ).start()

    def local_stt_engine(self):
        with self._local_stt_lock:
            if self._local_stt is None:
                from .nlu.stt_local_v2 import LocalNeuralSttEngine

                self._local_stt = LocalNeuralSttEngine(
                    mode=self._local_stt_mode,
                    profile_path=self._local_stt_profile_path,
                    assets_root=getattr(self.assets, "root", None),
                    before_gpu_wake_cb=self.evict_tts_before_stt_wake_if_needed,
                    whisper_idle_exit_sec=float(self._gpu_idle_park_sec),
                )
            return self._local_stt

    def park_local_stt(self) -> None:
        with self._local_stt_lock:
            eng = self._local_stt
        if eng is not None:
            was_gpu = False
            try:
                was_gpu = bool(eng.is_gpu_active())
                eng.park()
            except Exception:
                pass
            if was_gpu:
                trace_log("[GPU / ПАМЯТЬ]", "демон Whisper STT запаркован -> 0.0 MiB VRAM")

    def close_local_stt(self) -> None:
        with self._local_stt_lock:
            eng = self._local_stt
            self._local_stt = None
        if eng is not None:
            was_gpu = False
            try:
                was_gpu = bool(eng.is_gpu_active())
                eng.close()
            except Exception:
                pass
            if was_gpu:
                trace_log("[GPU / ПАМЯТЬ]", "демон Whisper STT выгружен -> 0.0 MiB VRAM")

    def _local_stt_active(self, *, ergo: bool, stop_only: bool = False) -> bool:
        if not ergo or stop_only or self._local_stt_mode == "vosk_only":
            return False
        try:
            return bool(self.local_stt_engine().is_active())
        except Exception:
            return False

    def _zero_vosk_enabled(self) -> bool:
        """Return True when Zero-Vosk neural STT pipeline is active and Vosk is not mocked by legacy tests."""
        if self._local_stt_mode == "vosk_only":
            return False
        try:
            import vosk

            rec_cls = getattr(vosk, "KaldiRecognizer", None)
            if rec_cls is not None and getattr(rec_cls, "__module__", "vosk") != "vosk":
                return False
        except Exception:
            pass
        try:
            eng = self.local_stt_engine()
            avail_fn = getattr(eng, "available", None)
            if callable(avail_fn):
                return bool(avail_fn())
            return bool(eng.is_active())
        except Exception:
            return False

    def _ensure_vosk_model(self) -> None:
        import vosk

        if self.model is not None:
            return
        rec_cls = getattr(vosk, "KaldiRecognizer", None)
        if rec_cls is not None and getattr(rec_cls, "__module__", "vosk") != "vosk":
            return
        vosk.SetLogLevel(-1)
        self.model = vosk.Model(str(self.assets.get("small")))

    def has_active_gpu_daemons(self) -> bool:
        """Return True without spawning anything if either GPU sidecar currently holds VRAM."""
        with self._local_stt_lock:
            stt_eng = self._local_stt
        with self._local_neural_lock:
            tts_eng = self._local_neural
        stt_gpu = bool(stt_eng is not None and stt_eng.is_gpu_active())
        tts_gpu = bool(tts_eng is not None and tts_eng.is_gpu_active())
        return stt_gpu or tts_gpu

    def park_gpu_daemons_async(self) -> bool:
        """Asynchronously park active GPU STT/TTS daemons to 0.0 MiB VRAM without blocking Qt UI."""
        if not self.has_active_gpu_daemons():
            return False
        with self._gpu_park_lock:
            if self._gpu_parking:
                return False
            self._gpu_parking = True

        def _park_worker() -> None:
            parked_names: list[str] = []
            try:
                with self._local_stt_lock:
                    stt_eng = self._local_stt
                if stt_eng is not None and stt_eng.is_gpu_active():
                    try:
                        stt_eng.park(only_gpu=True)
                        parked_names.append("Whisper GPU -> 0.0 MiB")
                    except Exception:
                        pass
                with self._local_neural_lock:
                    tts_eng = self._local_neural
                if tts_eng is not None and tts_eng.is_gpu_active():
                    try:
                        res = tts_eng.park()
                        if isinstance(res, dict) and res.get("event") == "parked":
                            parked_names.append("ESpeech GPU -> 0.0 MiB")
                    except Exception:
                        pass
                if parked_names:
                    trace_log("[GPU · ИГРОВОЙ СТОРОЖ]", "обнаружена игра — парковка: " + ", ".join(parked_names))
            finally:
                with self._gpu_park_lock:
                    self._gpu_parking = False

        t = threading.Thread(target=_park_worker, name="skynet-gpu-game-park", daemon=True)
        t.start()
        return True

    def prewarm_local_engines_async(
        self, *, gaming_active: bool | None = None, include_tts: bool = True
    ) -> dict[str, bool]:
        """Silently pre-warm active local neural STT/TTS daemons in background threads (0 audio output)."""
        from .nlu.reply_variants_v2 import (
            classify_gaming_load_level_v2,
            detect_gaming_foreground,
            detect_running_game_process_v2,
        )

        raw_game = (
            bool(detect_gaming_foreground() or detect_running_game_process_v2())
            if gaming_active is None
            else bool(gaming_active)
        )
        is_gaming = classify_gaming_load_level_v2(game_active=raw_game) != "none"
        if is_gaming:
            return {"stt": False, "tts": False}
        stt_started = False
        tts_started = False
        with self._local_stt_lock:
            stt_mode = self._local_stt_mode
        if stt_mode in ("auto_hybrid", "whisper_gpu"):
            try:
                stt_started = bool(self.local_stt_engine().prewarm_async(gaming_active=False))
            except Exception:
                stt_started = False
        if include_tts and self._local_neural_mode:
            try:
                tts_started = bool(self.local_neural_engine().prewarm_async(gaming_active=False))
            except Exception:
                tts_started = False
        return {"stt": stt_started, "tts": tts_started}

    def _edge_circuit_is_open(self) -> bool:
        with self._edge_circuit_lock:
            return time.monotonic() < self._edge_circuit_until

    def _reset_edge_circuit(self) -> None:
        with self._edge_circuit_lock:
            self._edge_circuit_until = 0.0

    def _open_edge_circuit(self, duration_s: float = _EDGE_CIRCUIT_OPEN_S) -> None:
        with self._edge_circuit_lock:
            self._edge_circuit_until = max(
                self._edge_circuit_until,
                time.monotonic() + max(0.0, float(duration_s)),
            )

    def warm_edge_socket(self) -> None:
        """Non-blocking pre-open of one standby IPv4 WebSocket to Edge TTS."""
        if self._local_neural_mode:
            return
        try:
            self._edge_warm.warm()
        except Exception:
            pass

    def warm_edge_session(self) -> None:
        """Lightweight preparation of the Edge TTS asyncio loop and aiohttp ClientSession without opening a WebSocket."""
        if self._local_neural_mode:
            return
        try:
            self._edge_warm.warm_session()
        except Exception:
            pass

    def drop_edge_warm(self) -> None:
        """Quietly drop the idle standby Edge TTS WebSocket."""
        try:
            self._edge_warm.drop_warm()
        except Exception:
            pass

    def close_edge_warm(self) -> None:
        """Close the warm Edge TTS WebSocket, session, background asyncio thread, and local neural daemons."""
        self.close_dictation_session()
        self.close_local_neural()
        self.close_local_stt()
        try:
            self._edge_warm.close()
        except Exception:
            pass

    def load(self,name):
        check(name in ("small","large"),"unknown_model")
        if name=="small" and self._zero_vosk_enabled():
            if name!=self.name:
                self.secondary.close()
                self.name = name
            return
        self._ensure_vosk_model()
        if name!=self.name:
            if name=="large":
                self.secondary.start()
            else:
                self.secondary.close()
            self.name = name

    def status(self):
        if self.model is None:
            if self.name=="small" and self._zero_vosk_enabled():
                return "малая"
            return "не загружена"
        return {"off":"малая","memory":"малая · для большой нужно 9,5 ГиБ",
                "missing":"малая · пакет не найден","loading":"малая · загрузка большой",
                "ready":"малая и большая","failed":"малая · ошибка декодера",
                "timeout":"малая · превышено время ожидания"}[self.secondary.state]

    def transcribe(self,frames):
        import vosk
        self._ensure_vosk_model()
        rec = vosk.KaldiRecognizer(self.model,16000)
        pieces = []
        for start in range(0,len(frames),3200):
            if rec.AcceptWaveform(frames[start:start+3200]):
                pieces.append(json.loads(rec.Result())["text"])
        pieces.append(json.loads(rec.FinalResult())["text"])
        return " ".join(v for v in pieces if v).strip()

    def readings(self,data,text,cancel,deadline,*,ergonomic=False):
        """One completed utterance only. Failure leaves the original text untouched."""
        import vosk
        from .voice import Readings,is_ergonomic_shell_command,split_ergonomic_command_chain
        from .language import interpret_request
        body = address(text,ergonomic=ergonomic)
        candidate = body or text
        max_buf = 18*32000 if ergonomic else 12*32000
        max_len = 384 if ergonomic else 120
        if (not data or len(data)>max_buf or body=="" or len(text)>max_len or
                interpret_request(candidate).skill!="DENY" or
                is_ergonomic_shell_command(candidate) or
                len(split_ergonomic_command_chain(candidate))>=2):
            return text
        if ergonomic:
            from .nlu import canonicalize_ergonomic_command,split_ergonomic_chain_v2
            if canonicalize_ergonomic_command(candidate).ok or split_ergonomic_chain_v2(candidate).is_chain:
                return text
        try:
            self._ensure_vosk_model()
            rec = vosk.KaldiRecognizer(self.model,16000)
            rec.SetMaxAlternatives(8)
            for i in range(0,len(data),1600):
                if time.monotonic()>=deadline or cancel and cancel.is_set():
                    break
                if rec.AcceptWaveform(bytes(data[i:i+1600])):
                    if i+1600<len(data):
                        return text
                    rows = json.loads(rec.Result())["alternatives"]
                    items = tuple(dict.fromkeys(r["text"].strip() for r in rows if r.get("text")))
                    if items and time.monotonic()<deadline and not (cancel and cancel.is_set()):
                        return Readings(text,items)
        except (RuntimeError,ValueError,TypeError,KeyError,AttributeError):
            pass
        return text

    def _utterance_zero_vosk(self,chunks,cancel=None,*,max_seconds=9,dictation_mode=False):
        from .nlu.stt_local_v2 import (
            NeuralVadSegmenter,
            filter_whisper_hallucination_v2,
            stabilize_streaming_dictation_v2,
        )
        from .voice import TurnPerfTracker,set_active_voice_perf

        vad = NeuralVadSegmenter(
            mode="dictation" if dictation_mode else "command_window",
            max_seconds=float(max_seconds),
        )
        stt_eng = self.local_stt_engine()
        streamer = None
        if dictation_mode and self._live_streaming_dictation:
            with self._live_dictation_lock:
                self._live_dictation_utt_seq += 1
                utt_seq = self._live_dictation_utt_seq
                self._live_dictation_latest = None
                self._live_dictation_consumed = None
                self._live_dictation_last_ticks = 0
            streamer = _DictationLiveStreamer(
                stt_eng,
                utt_seq=utt_seq,
                cancel=cancel,
                publish_fn=self._publish_live_dictation_partial,
            )

        def _finalize_segment(seg) -> str:
            nonlocal streamer
            ticks = 0
            if streamer is not None:
                ticks = streamer.stop_and_drain(timeout_s=0.18)
                streamer = None
                with self._live_dictation_lock:
                    self._live_dictation_last_ticks = ticks
            self.clear_live_dictation_partial()
            close_input(chunks,cancel)

            stt_res = None
            try:
                if dictation_mode and hasattr(stt_eng,"transcribe_dictation_pcm16"):
                    try:
                        stt_res = stt_eng.transcribe_dictation_pcm16(seg.pcm,beam_size=2,cancel=cancel)
                    except TypeError:
                        stt_res = stt_eng.transcribe_dictation_pcm16(seg.pcm,cancel=cancel)
                else:
                    try:
                        stt_res = stt_eng.transcribe_pcm16(seg.pcm,beam_size=2,cancel=cancel)
                    except TypeError:
                        stt_res = stt_eng.transcribe_pcm16(seg.pcm,cancel=cancel)
            except Exception:
                stt_res = None

            if stt_res is None:
                # Unexpected daemon unavailability -> graceful Vosk reserve on captured PCM
                try:
                    self._ensure_vosk_model()
                    fb_text = self.transcribe(seg.pcm)
                except Exception:
                    fb_text = ""
                if fb_text:
                    perf = TurnPerfTracker(source="voice", command=fb_text)
                    perf.set_end_silence(seg.end_silence_ms)
                    perf.set_stt(wake_ms=0.0, decode_ms=0.0, backend="Vosk", warm=True)
                    set_active_voice_perf(perf)
                    trace_log("[VOSK]",f"utterance · fallback · dur={seg.duration_s:.2f} с · «{fb_text}»")
                    return fb_text
                return ""

            eff_dur = max(seg.duration_s, getattr(seg, "span_s", 0.0))
            if stt_res.text:
                final_text = (
                    stabilize_streaming_dictation_v2(
                        stt_res.text,
                        "",
                        trailing_silence_blocks=seg.end_silence_blocks,
                        is_final=True,
                        duration_s=eff_dur,
                    )
                    if dictation_mode
                    else filter_whisper_hallucination_v2(stt_res.text, duration_s=eff_dur)
                )
                if final_text:
                    perf = TurnPerfTracker(source="voice", command=final_text)
                    perf.set_end_silence(seg.end_silence_ms)
                    perf.set_stt(
                        wake_ms=stt_res.wake_ms,
                        decode_ms=stt_res.decode_ms,
                        backend=stt_res.short_backend_label,
                        warm=not stt_res.cold_start,
                        speaker_emb=stt_res.speaker_emb,
                        speaker_ms=stt_res.speaker_ms,
                        duration_s=eff_dur,
                    )
                    set_active_voice_perf(perf)
                    mode_tag = "dictation" if dictation_mode else "command"
                    trace_log(
                        "[STT]",
                        f"Zero-Vosk · {stt_res.backend_label} · {mode_tag} · dur={seg.duration_s:.2f} с · decode={stt_res.decode_ms:.0f} мс · «{final_text}»",
                    )
                    if dictation_mode and _is_dictation_exit_command(final_text):
                        self.close_dictation_session()
                    return final_text
            set_active_voice_perf(None)
            trace_log(
                "[STT · ШУМ ОТБРОШЕН]",
                f"Zero-Vosk · {stt_res.backend_label} · dur={seg.duration_s:.2f} с · decode={stt_res.decode_ms:.0f} мс -> пусто (VAD)",
            )
            return ""

        block_idx = 0
        last_snap_block = -100
        last_snap_voiced = 0
        try:
            for block in chunks:
                check(cancel is None or not cancel.is_set(),"cancelled")
                block_idx += 1
                seg = vad.feed(block)
                if seg is None:
                    if streamer is not None and vad.voiced_blocks >= 9 and vad.voiced_blocks > last_snap_voiced:
                        due_periodic = (last_snap_voiced == 0) or ((block_idx - last_snap_block) >= 10)
                        due_micro_pause = vad.trailing_silence_blocks == 3
                        if due_periodic or due_micro_pause:
                            streamer.submit(bytes(vad.buffer), vad.trailing_silence_blocks)
                            last_snap_block = block_idx
                            last_snap_voiced = vad.voiced_blocks
                    continue
                return _finalize_segment(seg)
            if dictation_mode and (cancel is None or not cancel.is_set()):
                tail_seg = vad.flush()
                if tail_seg is not None:
                    return _finalize_segment(tail_seg)
            return ""
        finally:
            if streamer is not None:
                streamer.stop_and_drain(timeout_s=0.15)
            self.clear_live_dictation_partial()

    def utterance(self,chunks,cancel=None,*,choices=False,max_seconds=9,ergonomic=False,dictation=None):
        """End on a speech endpoint. Uses Zero-Vosk neural VAD in ergonomic mode when available."""
        ergo = bool(ergonomic or int(max_seconds)>9)
        dictation_mode = bool(ergo and not choices) if dictation is None else bool(dictation)
        if ergo and self._zero_vosk_enabled():
            return self._utterance_zero_vosk(
                chunks,
                cancel=cancel,
                max_seconds=max_seconds,
                dictation_mode=dictation_mode,
            )
        import vosk
        from .voice import Disagreement,Readings,TurnPerfTracker,set_active_voice_perf
        self._ensure_vosk_model()
        rec = vosk.KaldiRecognizer(self.model,16000)
        buffer = bytearray()
        buf_limit = max(12,int(max_seconds))*32000
        utterance_bytes = 0
        noise_db = -50.0
        active_speech_blocks = 0
        silent_after_speech = 0
        silent_limit = 11 if dictation_mode else 8
        for block in chunks:
            check(cancel is None or not cancel.is_set(),"cancelled")
            utterance_bytes += len(block)
            if (self.name=="large" or choices or ergo) and len(buffer)<=buf_limit:
                buffer.extend(block)
            if ergo:
                _lvl, db = pcm_level(block)
                speech_thr = min(-26.0, noise_db + 7.5)
                if db > speech_thr:
                    active_speech_blocks += 1
                    silent_after_speech = 0
                else:
                    alpha = 0.12 if active_speech_blocks == 0 else 0.04
                    noise_db = max(-56.0, min(-34.0, (1.0 - alpha) * noise_db + alpha * db))
                    if active_speech_blocks >= 5:
                        silent_after_speech += 1
            accepted = rec.AcceptWaveform(block)
            early_text = ""
            if not accepted and ergo and active_speech_blocks >= 5 and silent_after_speech >= silent_limit:
                try:
                    partial_txt = json.loads(rec.PartialResult()).get("partial", "").strip()
                except (ValueError, TypeError, KeyError):
                    partial_txt = ""
                if not partial_txt:
                    active_speech_blocks = 0
                    silent_after_speech = 0
                    buffer.clear()
                    utterance_bytes = 0
                    continue
                try:
                    early_text = json.loads(rec.FinalResult()).get("text", "").strip()
                except (ValueError, TypeError, KeyError):
                    early_text = ""
                if not early_text:
                    active_speech_blocks = 0
                    silent_after_speech = 0
                    buffer.clear()
                    utterance_bytes = 0
                    continue
            if accepted or early_text:
                text = early_text if early_text else json.loads(rec.Result())["text"].strip()
                if text:
                    dur = utterance_bytes/32000.0
                    end_silence_ms = round(silent_after_speech * 50.0, 2) if (ergo and silent_after_speech > 0) else 0.0
                    close_input(chunks,cancel)
                    if self._local_stt_active(ergo=ergo,stop_only=False) and buffer:
                        try:
                            stt_eng = self.local_stt_engine()
                            if dictation_mode and hasattr(stt_eng,"transcribe_dictation_pcm16"):
                                stt_res = stt_eng.transcribe_dictation_pcm16(bytes(buffer),cancel=cancel)
                            else:
                                stt_res = stt_eng.transcribe_pcm16(bytes(buffer),cancel=cancel)
                        except Exception:
                            stt_res = None
                        if stt_res is not None:
                            if stt_res.text:
                                perf = TurnPerfTracker(source="voice", command=stt_res.text)
                                perf.set_end_silence(end_silence_ms)
                                perf.set_stt(
                                    wake_ms=stt_res.wake_ms,
                                    decode_ms=stt_res.decode_ms,
                                    backend=stt_res.short_backend_label,
                                    warm=not stt_res.cold_start,
                                    speaker_emb=stt_res.speaker_emb,
                                    speaker_ms=stt_res.speaker_ms,
                                    duration_s=dur,
                                )
                                set_active_voice_perf(perf)
                                trace_log(
                                    "[STT]",
                                    f"{stt_res.backend_label} · dur={dur:.2f} с · decode={stt_res.decode_ms:.0f} мс · vosk=«{text}» -> «{stt_res.text}»",
                                )
                                return stt_res.text
                            set_active_voice_perf(None)
                            trace_log(
                                "[STT · ШУМ ОТБРОШЕН]",
                                f"{stt_res.backend_label} · dur={dur:.2f} с · decode={stt_res.decode_ms:.0f} мс · vosk=«{text}» -> пусто (VAD)",
                            )
                            return ""
                    t_dec = time.perf_counter()
                    if choices and self.name=="small":
                        out = self.readings(buffer,text,cancel,time.monotonic()+1,ergonomic=ergo)
                    else:
                        out = self.secondary.compare(buffer,text,cancel)
                    dec_ms = (time.perf_counter()-t_dec)*1000.0
                    perf = TurnPerfTracker(source="voice", command=text)
                    perf.set_end_silence(end_silence_ms)
                    perf.set_stt(wake_ms=0.0, decode_ms=dec_ms, backend="Vosk", warm=True)
                    set_active_voice_perf(perf)
                    extra = ""
                    if isinstance(out,Readings) and out.alternatives:
                        alts = ", ".join(f"«{a}»" for a in out.alternatives[:5])
                        extra = f" · альтернативы: [{alts}]"
                    elif isinstance(out,Disagreement):
                        extra = f" · большая модель: «{out.large}»"
                    trace_log("[VOSK]",f"utterance · dur={dur:.2f} с · decode={dec_ms:.0f} мс · «{text}»{extra}")
                    return out
                buffer.clear()
                utterance_bytes = 0
                active_speech_blocks = 0
                silent_after_speech = 0
        # A time limit is not a speech boundary. A prefix can be a valid but different command.
        return ""

    def _addressed_zero_vosk(self,chunks,cancel,validate=lambda:True,*,choices=False,max_duration=18.0):
        from .nlu.stt_local_v2 import (
            NeuralVadSegmenter,
            filter_whisper_hallucination_v2,
            resolve_neural_addressed_transcript_v2,
        )
        from .voice import TurnPerfTracker,set_active_voice_perf

        max_dur = 18.0 if float(max_duration)>9.0 else 9.0
        vad = NeuralVadSegmenter(mode="addressed", max_seconds=min(14.0, max_dur))
        last = time.monotonic()
        last_noise_log_ts = 0.0
        for block in chunks:
            check(not cancel.is_set(),"cancelled")
            if time.monotonic()-last>=1:
                check(validate(),"changed")
                last = time.monotonic()
            if not self._zero_vosk_enabled():
                return self._addressed_vosk(
                    chunks,cancel,validate,stop_only=False,choices=choices,max_duration=max_duration,ergonomic=True
                )
            seg = vad.feed(block)
            if vad.consume_prewarm_trigger():
                try:
                    self.prewarm_local_engines_async(include_tts=False)
                except TypeError:
                    self.prewarm_local_engines_async()
            if seg is None:
                continue
            check(validate() and not cancel.is_set(),"changed")
            stt_res = None
            try:
                stt_eng = self.local_stt_engine()
                stt_res = stt_eng.transcribe_pcm16(seg.pcm,cancel=cancel)
            except Exception:
                stt_res = None
            if stt_res is None:
                if cancel is not None and cancel.is_set():
                    check(False,"cancelled")
                # Graceful fallback to lazy Vosk reserve without crashing standby
                try:
                    self._ensure_vosk_model()
                    fb_text = self.transcribe(seg.pcm)
                except Exception:
                    fb_text = ""
                if fb_text and address(fb_text,ergonomic=True) is not None:
                    check(validate() and not cancel.is_set(),"changed")
                    close_input(chunks,cancel)
                    finished_ts = time.monotonic()
                    dur_fb = max(0.05,min(max_dur,seg.duration_s))
                    perf = TurnPerfTracker(source="voice", command=address(fb_text,ergonomic=True) or fb_text)
                    perf.set_end_silence(seg.end_silence_ms)
                    perf.set_stt(wake_ms=0.0, decode_ms=0.0, backend="Vosk", warm=True)
                    set_active_voice_perf(perf)
                    trace_log("[VOSK]",f"addressed · fallback · dur={dur_fb:.2f} с · «{fb_text}»")
                    return Endpoint(fb_text,finished_ts,dur_fb)
                if not fb_text and (not seg.pcm or seg.duration_s <= 0.05):
                    if cancel is not None:
                        cancel.wait(0.02)
                continue
            eff_dur = max(seg.duration_s, getattr(seg, "span_s", 0.0))
            cleaned_text = filter_whisper_hallucination_v2(stt_res.text, duration_s=eff_dur) if stt_res.text else ""
            if not cleaned_text:
                now_m = time.monotonic()
                if (now_m - last_noise_log_ts) >= 3.0:
                    last_noise_log_ts = now_m
                    trace_log(
                        "[STT · ШУМ ОТБРОШЕН]",
                        f"Zero-Vosk · {stt_res.backend_label} · dur={seg.duration_s:.2f} с · decode={stt_res.decode_ms:.0f} мс -> пусто (VAD)",
                    )
                continue
            kind, final_text = resolve_neural_addressed_transcript_v2(
                cleaned_text,
                seg.pcm,
                profile_path=self._local_stt_profile_path,
                duration_s=eff_dur,
            )
            if kind == "rejected_midstream":
                trace_log(
                    "[STT · ФОН ОТБРОШЕН]",
                    f"Zero-Vosk · {stt_res.backend_label} · midstream · «{stt_res.text}» (щит фона/3-го лица)",
                )
                continue
            if kind == "no_wake":
                trace_log(
                    "[STT · БЕЗ ОБРАЩЕНИЯ]",
                    f"Zero-Vosk · {stt_res.backend_label} · dur={seg.duration_s:.2f} с · decode={stt_res.decode_ms:.0f} мс · «{stt_res.text}»",
                )
                continue
            check(validate() and not cancel.is_set(),"changed")
            close_input(chunks,cancel)
            finished_ts = time.monotonic()
            duration = max(0.05,min(max_dur,float(seg.duration_s)))
            cmd_preview = address(final_text,ergonomic=True) or final_text
            perf = TurnPerfTracker(source="voice", command=cmd_preview)
            perf.set_end_silence(seg.end_silence_ms)
            perf.set_stt(
                wake_ms=stt_res.wake_ms,
                decode_ms=stt_res.decode_ms,
                backend=stt_res.short_backend_label,
                warm=not stt_res.cold_start,
                speaker_emb=stt_res.speaker_emb,
                speaker_ms=stt_res.speaker_ms,
                duration_s=duration,
            )
            set_active_voice_perf(perf)
            trace_log(
                "[STT]",
                f"Zero-Vosk · {stt_res.backend_label} · {kind} · dur={duration:.2f} с · decode={stt_res.decode_ms:.0f} мс · «{final_text}»",
            )
            return Endpoint(final_text,finished_ts,duration)
        return None

    def addressed(self,chunks,cancel,validate=lambda:True,*,stop_only=False,choices=False,max_duration=9.0,ergonomic=False):
        """Monitor open microphone stream for «Скайнет» address.
        Uses Zero-Vosk neural VAD + direct/midstream resolution in ergonomic mode when available.
        """
        ergo = bool(ergonomic or float(max_duration)>9.0)
        if ergo and not stop_only and self._zero_vosk_enabled():
            return self._addressed_zero_vosk(
                chunks,
                cancel,
                validate,
                choices=choices,
                max_duration=max_duration,
            )
        return self._addressed_vosk(
            chunks,
            cancel,
            validate,
            stop_only=stop_only,
            choices=choices,
            max_duration=max_duration,
            ergonomic=ergo,
        )

    def _addressed_vosk(self,chunks,cancel,validate=lambda:True,*,stop_only=False,choices=False,max_duration=9.0,ergonomic=False):
        """Keep Vosk running over silent intervals and unaddressed utterances.
        Only an endpoint with word timing can enter the short review channel.
        """
        import vosk
        from .voice import Disagreement,Readings,TurnPerfTracker,set_active_voice_perf
        self._ensure_vosk_model()
        rec = vosk.KaldiRecognizer(self.model,16000)
        rec.SetWords(True)
        from collections import deque
        ergo = bool(ergonomic or float(max_duration)>9.0)
        ergo_smart = bool(ergo and not stop_only)
        max_dur = 18.0 if float(max_duration)>9.0 else 9.0
        max_text = 384 if max_dur>9.0 else 256
        pre_roll = deque(maxlen=6)
        recent = deque(maxlen=max(240,int(max_dur*20)+40))
        need_recent = (not stop_only) and (self.name=="large" or choices or ergo)
        last = time.monotonic()
        noise_db = -50.0
        active_speech_blocks = 0
        silent_after_speech = 0
        partial_check_ctr = 0
        wake_prewarmed_this_utt = False
        early_checked_this_pause = False
        stream_audio_s = 0.0
        for block in chunks:
            check(not cancel.is_set(),"cancelled")
            if time.monotonic()-last>=1:
                check(validate(),"changed")
                last = time.monotonic()
            stream_audio_s += len(block) / 32000.0
            if not stop_only:
                if need_recent:
                    if not recent and pre_roll:
                        recent.extend(pre_roll)
                    recent.append(block)
                pre_roll.append(block)
            if ergo_smart:
                _lvl, db = pcm_level(block)
                speech_thr = min(-26.0, noise_db + 7.5)
                if db > speech_thr:
                    active_speech_blocks += 1
                    silent_after_speech = 0
                    early_checked_this_pause = False
                else:
                    alpha = 0.12 if active_speech_blocks == 0 else 0.04
                    noise_db = max(-56.0, min(-34.0, (1.0 - alpha) * noise_db + alpha * db))
                    if active_speech_blocks >= 5:
                        silent_after_speech += 1
                partial_check_ctr += 1
            accepted = rec.AcceptWaveform(block)
            if ergo_smart and not accepted and not early_checked_this_pause and not wake_prewarmed_this_utt and active_speech_blocks >= 1 and (partial_check_ctr % 4 == 0):
                try:
                    p_txt = json.loads(rec.PartialResult()).get("partial", "").strip()
                except (ValueError, TypeError, KeyError):
                    p_txt = ""
                if p_txt:
                    from .nlu.stt_local_v2 import has_midstream_wake_candidate_v2

                    if address(p_txt, ergonomic=True) is not None or has_midstream_wake_candidate_v2(p_txt):
                        wake_prewarmed_this_utt = True
                        try:
                            self.prewarm_local_engines_async(include_tts=False)
                        except TypeError:
                            self.prewarm_local_engines_async()
            early_result = None
            if ergo_smart and not accepted and not early_checked_this_pause and active_speech_blocks >= 5 and silent_after_speech >= 8:
                early_checked_this_pause = True
                try:
                    p_txt = json.loads(rec.PartialResult()).get("partial", "").strip()
                except (ValueError, TypeError, KeyError):
                    p_txt = ""
                if not p_txt:
                    active_speech_blocks = 0
                    silent_after_speech = 0
                    early_checked_this_pause = False
                    wake_prewarmed_this_utt = False
                    recent.clear()
                    continue
                from .nlu.stt_local_v2 import has_midstream_wake_candidate_v2

                if address(p_txt, ergonomic=True) is not None or has_midstream_wake_candidate_v2(p_txt):
                    if not wake_prewarmed_this_utt:
                        wake_prewarmed_this_utt = True
                        try:
                            self.prewarm_local_engines_async(include_tts=False)
                        except TypeError:
                            self.prewarm_local_engines_async()
                    try:
                        cand_res = json.loads(rec.FinalResult())
                    except (ValueError, TypeError, KeyError):
                        cand_res = {}
                    if cand_res.get("text", "").strip() and cand_res.get("result"):
                        early_result = cand_res
                    else:
                        # Safe fallback to standard behavior when FinalResult yields empty words.
                        active_speech_blocks = 0
                        silent_after_speech = 0
                        early_checked_this_pause = False
                        wake_prewarmed_this_utt = False
                        recent.clear()
                        continue
            if accepted or early_result is not None:
                result = early_result if early_result is not None else json.loads(rec.Result())
                text = result.get("text","").strip()
                words = result.get("result")
                cur_silent_blocks = silent_after_speech
                active_speech_blocks = 0
                silent_after_speech = 0
                early_checked_this_pause = False
                wake_prewarmed_this_utt = False
                if not text:
                    recent.clear()
                    continue
                duration = (words[-1]["end"]-words[0]["start"]) if words else 0.0
                if not words:
                    trace_log("[VOSK · ОТБРОШЕНО]",f"«{text}» — причина: нет временных меток слов")
                    recent.clear()
                    continue
                mid_slice = None
                tail_silence_s = None
                try:
                    delta_tail = stream_audio_s - float(words[-1]["end"])
                    if 0.0 <= delta_tail <= 2.5:
                        tail_silence_s = delta_tail
                except (KeyError, TypeError, ValueError):
                    tail_silence_s = None
                if tail_silence_s is None and cur_silent_blocks > 0:
                    tail_silence_s = cur_silent_blocks * 0.05
                end_silence_ms = round(max(0.0, (tail_silence_s if tail_silence_s is not None else 0.0) * 1000.0), 2)
                if stop_only:
                    if not interruption(text):
                        trace_log("[ЭХО КОЛОНОК · ИГНОР]",f"во время речи услышано «{text}» (dur={duration:.2f} с) — нет команды прерывания («Скайнет, замолчи/стоп/хватит» или «замолчи/стоп/хватит, Скайнет»)")
                        recent.clear()
                        continue
                elif address(text,ergonomic=ergo) is None:
                    if ergo_smart and recent:
                        from .nlu.stt_local_v2 import extract_midstream_wake_slice_v2

                        mid_slice = extract_midstream_wake_slice_v2(
                            words,
                            b"".join(recent),
                            sample_rate=16000,
                            tail_silence_s=tail_silence_s,
                        )
                    if mid_slice is None:
                        trace_log("[VOSK · ОТБРОШЕНО]",f"«{text}» (dur={duration:.2f} с) — причина: нет стартового обращения «Скайнет»")
                        recent.clear()
                        continue
                    duration = max(0.05, float(words[-1]["end"]) - float(mid_slice.wake_start_s))
                if not 0<duration<=max_dur:
                    trace_log("[VOSK · ОТБРОШЕНО]",f"«{text}» — причина: длительность {duration:.2f} с > лимита {max_dur:.1f} с")
                    recent.clear()
                    continue
                if mid_slice is None and len(text)>max_text:
                    trace_log("[VOSK · ОТБРОШЕНО]",f"«{text[:100]}…» (dur={duration:.2f} с) — причина: длина {len(text)} > лимита {max_text}")
                    recent.clear()
                    continue
                check(validate() and not cancel.is_set(),"changed")
                end = time.monotonic()
                close_input(chunks,cancel)
                raw_text = text
                pcm_for_stt = mid_slice.pcm_slice if mid_slice is not None else (b"".join(recent) if recent else b"")
                if self._local_stt_active(ergo=ergo,stop_only=stop_only) and pcm_for_stt and not stop_only:
                    try:
                        stt_res = self.local_stt_engine().transcribe_pcm16(pcm_for_stt,cancel=cancel)
                    except Exception:
                        stt_res = None
                    if stt_res is not None:
                        finished_ts = time.monotonic()
                        if stt_res.text:
                            from .nlu.stt_local_v2 import anchor_wake_prefix_v2, is_valid_midstream_command_v2

                            final_text = anchor_wake_prefix_v2(stt_res.text,vosk_verified_wake=True)
                            if mid_slice is not None:
                                tail_after_wake = address(final_text, ergonomic=True)
                                if not tail_after_wake or not is_valid_midstream_command_v2(
                                    tail_after_wake,
                                    profile_path=self._local_stt_profile_path,
                                ):
                                    trace_log(
                                        "[STT · ФОН ОТБРОШЕН]",
                                        f"{stt_res.backend_label} · midstream · vosk=«{raw_text}» -> «{final_text}» (не команда 2-го лица)",
                                    )
                                    set_active_voice_perf(None)
                                    return Endpoint("",finished_ts,duration)
                            cmd_preview = address(final_text, ergonomic=ergo) or final_text
                            perf = TurnPerfTracker(source="voice", command=cmd_preview)
                            perf.set_end_silence(end_silence_ms)
                            perf.set_stt(
                                wake_ms=stt_res.wake_ms,
                                decode_ms=stt_res.decode_ms,
                                backend=stt_res.short_backend_label,
                                warm=not stt_res.cold_start,
                            )
                            set_active_voice_perf(perf)
                            trace_log(
                                "[STT]",
                                f"{stt_res.backend_label} · addressed · dur={duration:.2f} с · decode={stt_res.decode_ms:.0f} мс · vosk=«{raw_text}» -> «{final_text}»",
                            )
                            return Endpoint(final_text,finished_ts,duration)
                        set_active_voice_perf(None)
                        trace_log(
                            "[STT · ШУМ ОТБРОШЕН]",
                            f"{stt_res.backend_label} · addressed · dur={duration:.2f} с · decode={stt_res.decode_ms:.0f} мс · vosk=«{raw_text}» -> пусто (VAD)",
                        )
                        return Endpoint("",finished_ts,duration)
                if mid_slice is not None:
                    from .nlu.stt_local_v2 import is_valid_midstream_command_v2

                    finished_ts = time.monotonic()
                    if not is_valid_midstream_command_v2(
                        mid_slice.command_tail_text,
                        profile_path=self._local_stt_profile_path,
                    ):
                        trace_log(
                            "[STT · ФОН ОТБРОШЕН]",
                            f"Vosk · midstream · «{raw_text}» (не команда 2-го лица)",
                        )
                        set_active_voice_perf(None)
                        return Endpoint("",finished_ts,duration)
                    final_mid = f"Скайнет, {mid_slice.command_tail_text}"
                    perf = TurnPerfTracker(source="voice", command=mid_slice.command_tail_text)
                    perf.set_end_silence(end_silence_ms)
                    perf.set_stt(wake_ms=0.0, decode_ms=0.0, backend="Vosk", warm=True)
                    set_active_voice_perf(perf)
                    trace_log("[VOSK]",f"addressed · midstream · dur={duration:.2f} с · «{raw_text}» -> «{final_mid}»")
                    return Endpoint(final_mid,finished_ts,duration)
                t_dec = time.perf_counter()
                if recent and self.name=="small":
                    text = self.readings(b"".join(recent),text,cancel,end+.70,ergonomic=ergo)
                elif recent:
                    text = self.secondary.compare(b"".join(recent),text,cancel,timeout=.70)
                dec_ms = (time.perf_counter()-t_dec)*1000.0
                finished_ts = time.monotonic()
                if not stop_only:
                    cmd_preview = address(raw_text, ergonomic=ergo) or raw_text
                    perf = TurnPerfTracker(source="voice", command=cmd_preview)
                    perf.set_end_silence(end_silence_ms)
                    perf.set_stt(wake_ms=0.0, decode_ms=dec_ms, backend="Vosk", warm=True)
                    set_active_voice_perf(perf)
                extra = ""
                if isinstance(text,Readings) and text.alternatives:
                    alts = ", ".join(f"«{a}»" for a in text.alternatives[:5])
                    extra = f" · альтернативы: [{alts}]"
                elif isinstance(text,Disagreement):
                    extra = f" · большая модель: «{text.large}»"
                trace_log("[VOSK]",f"addressed · dur={duration:.2f} с · decode={dec_ms:.0f} мс · «{raw_text}»{extra}")
                return Endpoint(text,finished_ts,duration)
        # No FinalResult on a broken stream, stopped microphone or partial tail.
        return None

    def wait_address(self,options,cancel):
        self.close_dictation_session()
        self.load(options["model"])
        ergo = bool(options.get("ergonomic_chain"))
        max_dur = 18.0 if ergo else 9.0
        if ergo and cancel is not None:
            try:
                setattr(cancel,"relaxed_audio",True)
            except (AttributeError,TypeError):
                pass
        auto_heal = bool(
            ergo
            and self._zero_vosk_enabled()
            and not bool(options.get("disable_standby_auto_heal"))
        )
        if not auto_heal:
            binding = input_binding(options["device"])
            device = binding[0]
            def valid():
                return input_binding(options["device"])==binding
            with closing(blocks(None,cancel,device)) as stream:
                endpoint = self.addressed(stream,cancel,valid,choices=True,max_duration=max_dur,ergonomic=ergo)
            check(not cancel.is_set(),"cancelled")
            check(endpoint is not None and valid(),"changed")
            return endpoint

        consecutive_faults = 0
        binding = input_binding(options["device"])
        device = binding[0]
        while True:
            attempt_t0 = time.monotonic()
            try:
                def valid(b=binding):
                    return input_binding(options["device"])==b
                with closing(blocks(None,cancel,device)) as stream:
                    endpoint = self.addressed(stream,cancel,valid,choices=True,max_duration=max_dur,ergonomic=ergo)
                check(not (cancel is not None and cancel.is_set()),"cancelled")
                check(endpoint is not None and valid(),"changed")
                return endpoint
            except Exception as exc:
                if cancel is not None and cancel.is_set():
                    raise
                reason = str(exc)
                is_transient = (
                    (isinstance(exc,ValueError) and reason in ("input_overrun","stale_audio","input_stalled","changed","no_input"))
                    or isinstance(exc,OSError)
                    or type(exc).__name__=="PortAudioError"
                )
                if not is_transient:
                    raise
                if (time.monotonic()-attempt_t0)>=3.0:
                    consecutive_faults = 0
                consecutive_faults += 1
                if consecutive_faults>4:
                    raise
                act = getattr(cancel,"activity",None)
                if act is not None and act.mic==Mic.ERROR:
                    act.mic = Mic.OPENING
                trace_log(
                    "[МИКРОФОН · АВТОВОССТАНОВЛЕНИЕ]",
                    f"транзиентная заминка аудиопотока ({reason or type(exc).__name__}, попытка {consecutive_faults}/4) — переоткрываю дежурство",
                )
                wait_fn = getattr(cancel,"wait",None)
                if callable(wait_fn):
                    if wait_fn(0.20):
                        check(False,"cancelled")
                else:
                    for _ in range(5):
                        if cancel is not None and cancel.is_set():
                            check(False,"cancelled")
                        time.sleep(0.04)
                check(not (cancel is not None and cancel.is_set()),"cancelled")
                try:
                    binding = input_binding(options["device"])
                    device = binding[0]
                except Exception as bind_exc:
                    if cancel is not None and cancel.is_set():
                        raise
                    bind_reason = str(bind_exc)
                    bind_transient = (
                        (isinstance(bind_exc,ValueError) and bind_reason in ("input_overrun","stale_audio","input_stalled","changed","no_input"))
                        or isinstance(bind_exc,OSError)
                        or type(bind_exc).__name__=="PortAudioError"
                    )
                    if not bind_transient or consecutive_faults>=4:
                        raise
                continue

    def hear(self,options,cancel,*,choices=False):
        self.load(options["model"])
        check(not cancel.is_set(),"cancelled")
        binding = input_binding(options["device"])
        ergo = bool(options.get("ergonomic_chain"))
        dictation_flag = None
        if self._dictation_active_provider is not None:
            try:
                dictation_flag = bool(self._dictation_active_provider())
            except Exception:
                dictation_flag = None
        extend = True if (ergo and dictation_flag is True) else (options.get("finish_phrase") is True)
        max_sec = 18 if ergo else 9
        listen_sec = max_sec if (ergo and dictation_flag is True) else options["seconds"]
        use_continuous = bool(
            ergo
            and dictation_flag is True
            and not choices
            and self._zero_vosk_enabled()
            and _should_use_dictation_audio_session()
        )
        if use_continuous:
            with self._dictation_audio_lock:
                sess = self._dictation_audio_session
                if sess is not None and (sess.is_closed or sess.binding != binding):
                    old_sess = sess
                    self._dictation_audio_session = None
                    sess = None
                else:
                    old_sess = None
            if old_sess is not None:
                old_sess.close()
            if sess is None:
                sess = _DictationAudioSession(binding, idle_timeout_s=1.2)
                with self._dictation_audio_lock:
                    if self._dictation_audio_session is not None:
                        extra = self._dictation_audio_session
                    else:
                        extra = None
                    self._dictation_audio_session = sess
                if extra is not None:
                    extra.close()
            try:
                with closing(sess.iter_blocks(cancel, max_seconds=max_sec)) as stream:
                    text = self.utterance(
                        stream,
                        cancel,
                        choices=choices,
                        max_seconds=max_sec,
                        ergonomic=ergo,
                        dictation=dictation_flag,
                    )
                if cancel.is_set() or (text and _is_dictation_exit_command(text)):
                    self.close_dictation_session()
            finally:
                stream_dead = not bool(getattr(getattr(sess, "_stream", None), "active", True))
                if cancel.is_set() or stream_dead:
                    self.close_dictation_session()
                else:
                    with self._dictation_audio_lock:
                        cur_sess = self._dictation_audio_session
                    if cur_sess is sess and not sess.is_closed:
                        sess.arm_idle_watchdog()
        else:
            self.close_dictation_session()
            with closing(blocks(listen_sec,cancel,binding[0],extend=extend,max_seconds=max_sec)) as stream:
                text = self.utterance(
                    stream,
                    cancel,
                    choices=choices,
                    max_seconds=max_sec,
                    ergonomic=ergo,
                    dictation=dictation_flag,
                )
        check(not cancel.is_set(),"cancelled")
        check(binding==input_binding(options["device"]),"changed")
        return text

    def speak(self,text,options,cancel):
        self.close_dictation_session()
        if cancel.is_set():
            return False
        if not options.get("interrupt"):
            return self.play(text,options,cancel)
        # This reader holds neither Host nor the voice proposal channel.
        # It can only cancel this playback. The microphone closes before normal listening resumes.
        finished = threading.Event()
        errors = []
        ergo_soft_monitor = bool(options.get("edge_direct") or options.get("ergonomic_chain"))
        reader_stop = getattr(cancel,"monitor",None)
        class Stop:
            kind = "monitor"
            activity = getattr(cancel,"activity",None)
            level = 0.0
            db_fs = -60.0

            @staticmethod
            def set_level(lvl,db):
                if Stop.is_set():
                    lvl,db = 0.0,-60.0
                Stop.level,Stop.db_fs = float(lvl),float(db)
                if reader_stop is not None:
                    reader_stop.set_level(lvl,db)

            @staticmethod
            def is_set():
                return finished.is_set() or cancel.is_set() or bool(reader_stop and reader_stop.is_set())
        def monitor():
            stopped = False
            try:
                if Stop.is_set():
                    stopped = bool(reader_stop and reader_stop.requested)
                    return
                binding = input_binding(options["device"])
                with closing(blocks(None,Stop,binding[0])) as stream:
                    signal = self.addressed(stream,Stop,lambda:binding==input_binding(options["device"]),
                                            stop_only=True)
                check(not Stop.is_set(),"cancelled")
                check(signal and interruption(signal.text),"monitor_ended")
                if not finished.is_set():
                    cancel.set()
            except Exception as exc:
                stopped = Stop.is_set() and isinstance(exc,ValueError) and str(exc)=="cancelled"
                if not stopped:
                    raw_reason = str(exc) if isinstance(exc,ValueError) else type(exc).__name__
                    reason = raw_reason if raw_reason in (
                        "input_stalled","input_overrun","stale_audio","changed") else "monitor"
                    errors.append(reason)
                    if reader_stop:
                        reader_stop.fault = reason
                    if ergo_soft_monitor and reason in ("input_overrun","stale_audio","input_stalled","monitor"):
                        trace_log("[МОНИТОР]",f"транзиентная заминка монитора перебивания ({reason}: {raw_reason}) — живая озвучка продолжена")
                    else:
                        cancel.set()
            finally:
                if reader_stop:
                    reader_stop.finish(stopped)
        check(self.name==options["model"],"model_not_loaded")
        reader = threading.Thread(target=monitor,daemon=True)
        reader.start()
        try:
            ok = self.play(text,options,cancel)
        finally:
            if reader_stop:
                reader_stop.set()
            finished.set()
            reader.join()
        if errors:
            if ergo_soft_monitor and ok and not cancel.is_set():
                act = getattr(cancel,"activity",None)
                if act is not None and act.mic==Mic.ERROR:
                    act.mic = Mic.OFF
                trace_log("[МОНИТОР]",f"предупреждение монитора перебивания ({', '.join(errors)}) после речи — дежурство сохранено")
                return ok
            check(not errors,"monitor_unavailable")
        return ok

    def speak_stream(self, sentence_queue, options, cancel, *, on_cancel=None) -> bool:
        """Stream sentence-by-sentence neural TTS playback with live interruption monitor and instant cancel."""
        self.close_dictation_session()
        if cancel.is_set():
            if callable(on_cancel):
                try:
                    on_cancel()
                except Exception:
                    pass
            return False

        def _drain_and_play() -> bool:
            played_any = False
            while True:
                if cancel.is_set():
                    if callable(on_cancel):
                        try:
                            on_cancel()
                        except Exception:
                            pass
                    return False
                try:
                    item = sentence_queue.get(timeout=0.04)
                except queue.Empty:
                    continue
                if item is None:
                    return played_any
                phrase = str(item or "").strip()
                if not phrase:
                    continue
                ok_one = self.play(phrase, options, cancel)
                if cancel.is_set():
                    if callable(on_cancel):
                        try:
                            on_cancel()
                        except Exception:
                            pass
                    return False
                if ok_one:
                    played_any = True

        if not options.get("interrupt"):
            return _drain_and_play()

        finished = threading.Event()
        errors: list[str] = []
        ergo_soft_monitor = bool(options.get("edge_direct") or options.get("ergonomic_chain"))
        reader_stop = getattr(cancel, "monitor", None)

        class Stop:
            kind = "monitor"
            activity = getattr(cancel, "activity", None)
            level = 0.0
            db_fs = -60.0

            @staticmethod
            def set_level(lvl, db):
                if Stop.is_set():
                    lvl, db = 0.0, -60.0
                Stop.level, Stop.db_fs = float(lvl), float(db)
                if reader_stop is not None:
                    reader_stop.set_level(lvl, db)

            @staticmethod
            def is_set():
                return finished.is_set() or cancel.is_set() or bool(reader_stop and reader_stop.is_set())

        def monitor():
            stopped = False
            try:
                if Stop.is_set():
                    stopped = bool(reader_stop and reader_stop.requested)
                    return
                binding = input_binding(options["device"])
                with closing(blocks(None, Stop, binding[0])) as stream:
                    signal = self.addressed(
                        stream,
                        Stop,
                        lambda: binding == input_binding(options["device"]),
                        stop_only=True,
                    )
                check(not Stop.is_set(), "cancelled")
                check(signal and interruption(signal.text), "monitor_ended")
                if not finished.is_set():
                    cancel.set()
                    if callable(on_cancel):
                        try:
                            on_cancel()
                        except Exception:
                            pass
            except Exception as exc:
                stopped = Stop.is_set() and isinstance(exc, ValueError) and str(exc) == "cancelled"
                if not stopped:
                    raw_reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                    reason = (
                        raw_reason
                        if raw_reason in ("input_stalled", "input_overrun", "stale_audio", "changed")
                        else "monitor"
                    )
                    errors.append(reason)
                    if reader_stop:
                        reader_stop.fault = reason
                    if ergo_soft_monitor and reason in ("input_overrun", "stale_audio", "input_stalled", "monitor"):
                        trace_log(
                            "[МОНИТОР]",
                            f"транзиентная заминка монитора перебивания ({reason}: {raw_reason}) — живая озвучка продолжена",
                        )
                    else:
                        cancel.set()
                        if callable(on_cancel):
                            try:
                                on_cancel()
                            except Exception:
                                pass
            finally:
                if reader_stop:
                    reader_stop.finish(stopped)

        check(self.name == options["model"], "model_not_loaded")
        reader = threading.Thread(target=monitor, daemon=True)
        reader.start()
        try:
            ok = _drain_and_play()
        finally:
            if reader_stop:
                reader_stop.set()
            finished.set()
            reader.join()
        if errors:
            if ergo_soft_monitor and ok and not cancel.is_set():
                act = getattr(cancel, "activity", None)
                if act is not None and act.mic == Mic.ERROR:
                    act.mic = Mic.OFF
                return ok
            check(not errors, "monitor_unavailable")
        return ok

    def render(self,text,voice,speed=100,*,cancel=None):
        check(1<=len(text)<=400 and 70<=speed<=150,"speech_size")
        if cancel is not None and cancel.is_set():
            return None
        if voice=="ruslan":
            folder = self.assets.get("piper")
            with tempfile.TemporaryDirectory() as work:
                path = Path(work)/"reply.wav"
                args = [folder/"piper.exe","-q","-m",folder/"ruslan.onnx","--espeak_data",
                        folder/"espeak-ng-data","--length_scale",str(100/speed),"-f",path]
                if _synthesize(args,(text+"\n").encode(),12,cancel,folder) is None:
                    return None
                data = path.read_bytes()
        else:
            token = {"irina":"MSTTS_V110_ruRU_IrinaM","pavel":"MSTTS_V110_ruRU_PavelM"}[voice]
            payload = dict(token=token,speed=speed,ssml=ssml(text))
            data = _synthesize(command(),json.dumps(payload).encode(),14,cancel)
            if data is None:
                return None
        waveform(data)
        return data

    def _cache_dir_for(self,options) -> Path | None:
        if not options.get("edge_direct"):
            return None
        raw = options.get("tts_cache_dir")
        if not raw:
            return None
        return Path(raw)

    def stop_edge_prewarm(self) -> None:
        with self._prewarm_lock:
            stop_evt = self._prewarm_stop
            self._prewarm_stop = None
            self._prewarm_target = None
            if stop_evt is not None:
                stop_evt.set()

    def start_edge_prewarm(
        self,
        *,
        speed: int,
        cache_dir: Path | None,
        phrases: tuple[str, ...] = EDGE_PREWARM_PHRASES,
        pause: float = 0.35,
        initial_delay: float = 0.3,
        backoff_scale: float = 1.0,
    ) -> None:
        if self._local_neural_mode:
            return
        speed_i = max(70, min(150, int(speed)))
        target = (speed_i, str(cache_dir) if cache_dir is not None else None)
        with self._prewarm_lock:
            if (
                self._prewarm_target == target
                and self._prewarm_thread is not None
                and self._prewarm_thread.is_alive()
                and self._prewarm_stop is not None
                and not self._prewarm_stop.is_set()
            ):
                return
            if self._prewarm_stop is not None:
                self._prewarm_stop.set()
            stop_evt = threading.Event()
            self._prewarm_stop = stop_evt
            self._prewarm_target = target

            def _worker():
                if initial_delay > 0 and stop_evt.wait(initial_delay):
                    return
                try:
                    import asyncio
                    import edge_tts
                except Exception:
                    return
                comm_cls = getattr(edge_tts, "Communicate", None)
                if not callable(getattr(comm_cls, "stream", None)):
                    return
                if get_msacm32() is None:
                    return
                consecutive_failures = 0
                scale = max(0.0, float(backoff_scale))
                for _pass_idx in range(2):
                    if stop_evt.is_set():
                        return
                    pending_uncached = False
                    for raw_phrase in phrases:
                        if stop_evt.is_set():
                            return
                        sanitized = sanitize_for_cloud_tts(raw_phrase, None)
                        rendered = edge_text(sanitized)
                        if not _is_edge_cacheable(sanitized, rendered, None):
                            continue
                        key = _edge_cache_key(speed_i, rendered)
                        if self._edge_cache.has(key, disk_dir=cache_dir):
                            continue
                        try:
                            mp3 = self._fetch_edge_mp3(edge_tts, asyncio, rendered, speed_i, stop_evt, timeout_s=8.0)
                            if not mp3 and not stop_evt.is_set():
                                raise ValueError("no_audio")
                        except Exception:
                            if stop_evt.is_set():
                                return
                            pending_uncached = True
                            consecutive_failures += 1
                            backoff = min(15.0, 2.0 * consecutive_failures) * scale
                            if backoff > 0 and stop_evt.wait(backoff):
                                return
                            continue
                        if stop_evt.is_set():
                            return
                        if mp3:
                            consecutive_failures = 0
                            self._reset_edge_circuit()
                            self._edge_cache.put(key, mp3, disk_dir=cache_dir)
                        if pause > 0 and stop_evt.wait(pause):
                            return
                    if not pending_uncached:
                        return

            thread = threading.Thread(target=_worker, name="skynet-edge-prewarm", daemon=True)
            self._prewarm_thread = thread
            thread.start()

    @staticmethod
    def _fetch_edge_mp3(edge_tts, asyncio_mod, rendered_text: str, speed: int, stop_evt, *, timeout_s: float = 10.0) -> bytes:
        async def _pull() -> bytes:
            tts = edge_tts.Communicate(
                rendered_text,
                voice=_EDGE_VOICE,
                rate=f"{speed - 100:+d}%",
                volume="+0%",
            )
            buf = bytearray()
            async def _collect() -> bytes:
                async for msg in tts.stream():
                    if stop_evt.is_set():
                        return b""
                    if isinstance(msg, dict) and msg.get("type") == "audio":
                        chunk = msg.get("data")
                        if chunk:
                            buf.extend(chunk)
                            check(len(buf) <= _EDGE_MAX_MP3_BYTES, "speech_file")
                return bytes(buf)

            task = asyncio_mod.create_task(_collect())
            try:
                async with asyncio_mod.timeout(timeout_s):
                    while not task.done():
                        if stop_evt.is_set():
                            return b""
                        await asyncio_mod.wait((task,), timeout=0.05)
                    return task.result()
            finally:
                if not task.done():
                    task.cancel()
                await asyncio_mod.gather(task, return_exceptions=True)

        return asyncio_mod.run(_pull())

    @staticmethod
    def _play_mp3_file_legacy(output: Path, cancel) -> bool:
        import ctypes
        if cancel.is_set():
            return False
        use_fallback = False
        ole32 = getattr(ctypes.windll,"ole32",None)
        com_inited = False
        if ole32 is not None:
            try:
                com_inited = int(ole32.CoInitializeEx(None,2)) in (0,1)
            except Exception:
                com_inited = False
        try:
            send = ctypes.windll.winmm.mciSendStringW
            name = "voice"+secrets.token_hex(5)
            if send(f'open "{output}" type mpegvideo alias {name}',None,0,None)!=0:
                use_fallback = True
            else:
                opened = True
                try:
                    if cancel.is_set():
                        return False
                    if send("play "+name,None,0,None)!=0:
                        use_fallback = True
                    else:
                        with playback(cancel):
                            end = time.monotonic()+60
                            while not cancel.wait(0.1) and time.monotonic()<end:
                                state = ctypes.create_unicode_buffer(50)
                                check(send(f"status {name} mode",state,len(state),None)==0,"playback")
                                if state.value=="stopped":
                                    return True
                            return False
                finally:
                    if opened:
                        rc_close = send("close "+name,None,0,None)
                        if not use_fallback:
                            check(rc_close==0,"playback_close")
        finally:
            if com_inited and ole32 is not None:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass
        if use_fallback:
            return _play_mp3_mediaplayer(output,cancel)
        return False

    def _play_mp3_buffer_fallback(self, mp3_bytes: bytes, cancel) -> bool:
        if cancel.is_set():
            return False
        check(0 < len(mp3_bytes) <= _EDGE_MAX_MP3_BYTES, "speech_file")
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "reply.mp3"
            output.write_bytes(mp3_bytes)
            check('"' not in str(output), "speech_file")
            return self._play_mp3_file_legacy(output, cancel)

    def _online_legacy(self, edge_tts, rendered_text: str, options, cancel, *, attempts: int = 2) -> bool:
        import asyncio
        tries = max(1, int(attempts))
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)/"reply.mp3"
            vol = _edge_volume(options["gain"])
            async def generate():
                if cancel.is_set():
                    return
                tts = edge_tts.Communicate(rendered_text,voice=_EDGE_VOICE,
                    rate=f"{options['speed']-100:+d}%",volume=vol)
                task = asyncio.create_task(tts.save(str(output)))
                try:
                    async with asyncio.timeout(12):
                        while not task.done():
                            if cancel.is_set():
                                return
                            await asyncio.wait((task,),timeout=.05)
                        task.result()
                finally:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
            for attempt in range(tries):
                if cancel.is_set():
                    return False
                try:
                    output.unlink(missing_ok=True)
                    asyncio.run(generate())
                    if cancel.is_set():
                        return False
                    check(0<output.stat().st_size<=_EDGE_MAX_MP3_BYTES and '"' not in str(output),"speech_file")
                    break
                except Exception:
                    if cancel.is_set() or attempt==tries-1:
                        raise
            if cancel.is_set():
                return False
            return self._play_mp3_file_legacy(output,cancel)

    @staticmethod
    def _maybe_heal_own_mixer(stream, *, enabled: bool = True) -> bool:
        """Unmute/raise SkynetVS's own WASAPI session if muted or < 25% when live RawOutputStream opens."""
        if not enabled:
            return True
        if not getattr(type(stream), "__module__", "").startswith("sounddevice"):
            return True
        try:
            from .ducking import _heal_own_session_volume_detailed

            found, _healed = _heal_own_session_volume_detailed()
            return found
        except Exception:
            return True

    def _play_cached_mp3_acm(
        self,
        mp3_bytes: bytes,
        gain: int,
        cancel,
        *,
        live_audio_heal: bool = True,
        on_first_audio=None,
    ) -> bool:
        import sounddevice as sd
        if cancel.is_set():
            return False
        scale = _edge_pcm_scale(gain)
        with _AcmMp3Decoder() as dec:
            pcm = bytearray()
            pcm.extend(dec.feed(mp3_bytes))
            pcm.extend(dec.flush())
            rate = dec.sample_rate
        check(rate is not None and 8000 <= rate <= 48000 and len(pcm) >= 2, "pcm_decode")
        if cancel.is_set():
            return False
        chunk_bytes = max(2, (int(rate * 0.03) * 2) & ~1)
        setter = getattr(cancel, "set_speech_level", None)
        first_written = False
        with device_stream(sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")) as out, playback(cancel):
            own_mixer_checked = self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
            pos = 0
            total = len(pcm) & ~1
            while pos < total and not cancel.is_set():
                piece = bytes(pcm[pos:pos + chunk_bytes])
                pos += chunk_bytes
                scaled = _scale_pcm16(piece, scale)
                if cancel.is_set():
                    break
                if setter:
                    setter(*pcm_level(scaled))
                if not first_written:
                    first_written = True
                    if on_first_audio is not None:
                        on_first_audio(time.perf_counter())
                out.write(scaled)
                if not own_mixer_checked:
                    self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                    own_mixer_checked = True
            if cancel.is_set():
                out.abort(ignore_errors=False)
                return False
            out.stop(ignore_errors=False)
        return True

    def _online_stream_attempt(
        self,
        edge_tts,
        rendered_text: str,
        speed: int,
        gain: int,
        cancel,
        *,
        cacheable: bool,
        cache_key: str,
        disk_dir: Path | None,
        allow_warm: bool = True,
        connect_timeout_s: float = _EDGE_CONNECT_TIMEOUT_S,
        first_audio_after_ssml_s: float = _EDGE_FIRST_AUDIO_AFTER_SSML_S,
        phase1_deadline_s: float = _EDGE_PHASE1_DEADLINE_S,
        first_chunk_timeout_s: float | None = None,
        live_audio_heal: bool = True,
        on_first_audio=None,
    ) -> tuple[bool, bool, BaseException | None]:
        """Run one streaming attempt. Returns (played_ok, allow_retry, error)."""
        import asyncio
        import sounddevice as sd

        if cancel.is_set():
            return (False, False, None)

        conn_timeout = max(0.05, float(connect_timeout_s))
        audio_after_ssml_timeout = max(
            0.05,
            float(first_chunk_timeout_s if first_chunk_timeout_s is not None else first_audio_after_ssml_s),
        )
        phase1_timeout = max(0.05, float(phase1_deadline_s))

        pcm_queue: queue.Queue = queue.Queue()
        mp3_accum = bytearray()
        stop_producer = threading.Event()
        stream_done = threading.Event()
        stream_completed = [False]
        acm_broken_flag = [False]
        loop_lock = threading.Lock()
        loop_ref: list = [None, None]
        warm_fut: list = [None]
        comm_cls = getattr(edge_tts, "Communicate", None)
        use_warm_client = bool(allow_warm and getattr(comm_cls, "__module__", "").startswith("edge_tts"))

        def _abort_producer() -> None:
            stop_producer.set()
            fut = warm_fut[0]
            if fut is not None:
                try:
                    fut.cancel()
                except Exception:
                    pass
            with loop_lock:
                loop, task = loop_ref[0], loop_ref[1]
            if loop is not None and task is not None:
                try:
                    loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    pass

        async def _async_warm_pull() -> None:
            dec = _AcmMp3Decoder()
            acm_broken = False

            def _on_audio(data: bytes) -> None:
                nonlocal acm_broken
                self._reset_edge_circuit()
                mp3_accum.extend(data)
                check(len(mp3_accum) <= _EDGE_MAX_MP3_BYTES, "speech_file")
                if not acm_broken:
                    try:
                        pcm = dec.feed(data)
                    except Exception as exc:
                        acm_broken = True
                        acm_broken_flag[0] = True
                        dec.close()
                        pcm_queue.put(("acm_error", exc, None))
                        return
                    if pcm:
                        pcm_queue.put(("pcm", dec.sample_rate, pcm))

            try:
                if stop_producer.is_set() or cancel.is_set():
                    return
                await self._edge_warm.stream_chunks_on_loop(
                    rendered_text,
                    speed=speed,
                    on_audio=_on_audio,
                    should_stop=lambda: stop_producer.is_set() or cancel.is_set(),
                    timeout_s=20.0,
                    connect_timeout_s=conn_timeout,
                    first_audio_after_ssml_s=audio_after_ssml_timeout,
                    phase1_deadline_s=phase1_timeout,
                )
                if stop_producer.is_set() or cancel.is_set():
                    return
                check(len(mp3_accum) > 0, "no_audio")
                if not acm_broken:
                    try:
                        tail = dec.flush()
                    except Exception as exc:
                        acm_broken = True
                        acm_broken_flag[0] = True
                        pcm_queue.put(("acm_error", exc, None))
                    else:
                        if tail:
                            pcm_queue.put(("pcm", dec.sample_rate, tail))
                stream_completed[0] = True
                pcm_queue.put(("eof", dec.sample_rate, None))
            except asyncio.CancelledError:
                return
            except Exception as exc:
                if not (stop_producer.is_set() or cancel.is_set()):
                    pcm_queue.put(("error", exc, None))
            finally:
                dec.close()
                stream_done.set()

        async def _async_pull() -> None:
            loop = asyncio.get_running_loop()
            task = asyncio.current_task()
            with loop_lock:
                loop_ref[0] = loop
                loop_ref[1] = task
                already_stopped = stop_producer.is_set() or cancel.is_set()
            if already_stopped:
                return
            tts = edge_tts.Communicate(
                rendered_text,
                voice=_EDGE_VOICE,
                rate=f"{speed - 100:+d}%",
                volume="+0%",
            )
            dec = _AcmMp3Decoder()
            acm_broken = False
            try:
                agen = tts.stream()
                try:
                    first_deadline = time.monotonic() + phase1_timeout
                    got_first_audio = False
                    async with asyncio.timeout(20):
                        while True:
                            if stop_producer.is_set() or cancel.is_set():
                                return
                            try:
                                if not got_first_audio:
                                    rem = first_deadline - time.monotonic()
                                    if rem <= 0.0:
                                        raise TimeoutError("edge_first_chunk_timeout")
                                    msg = await asyncio.wait_for(agen.__anext__(), timeout=rem)
                                else:
                                    msg = await agen.__anext__()
                            except StopAsyncIteration:
                                break
                            if stop_producer.is_set() or cancel.is_set():
                                return
                            if not isinstance(msg, dict) or msg.get("type") != "audio":
                                continue
                            data = msg.get("data")
                            if not data:
                                continue
                            got_first_audio = True
                            self._reset_edge_circuit()
                            mp3_accum.extend(data)
                            check(len(mp3_accum) <= _EDGE_MAX_MP3_BYTES, "speech_file")
                            if not acm_broken:
                                try:
                                    pcm = dec.feed(data)
                                except Exception as exc:
                                    acm_broken = True
                                    acm_broken_flag[0] = True
                                    dec.close()
                                    pcm_queue.put(("acm_error", exc, None))
                                    continue
                                if pcm:
                                    pcm_queue.put(("pcm", dec.sample_rate, pcm))
                finally:
                    aclose = getattr(agen, "aclose", None)
                    if callable(aclose):
                        try:
                            await aclose()
                        except Exception:
                            pass
                if stop_producer.is_set() or cancel.is_set():
                    return
                check(len(mp3_accum) > 0, "no_audio")
                if not acm_broken:
                    try:
                        tail = dec.flush()
                    except Exception as exc:
                        acm_broken = True
                        acm_broken_flag[0] = True
                        pcm_queue.put(("acm_error", exc, None))
                    else:
                        if tail:
                            pcm_queue.put(("pcm", dec.sample_rate, tail))
                stream_completed[0] = True
                pcm_queue.put(("eof", dec.sample_rate, None))
            except asyncio.CancelledError:
                return
            except Exception as exc:
                if not (stop_producer.is_set() or cancel.is_set()):
                    pcm_queue.put(("error", exc, None))
            finally:
                dec.close()
                with loop_lock:
                    loop_ref[0] = None
                    loop_ref[1] = None
                stream_done.set()

        def _producer_main() -> None:
            try:
                asyncio.run(_async_pull())
            except Exception as exc:
                if not (stop_producer.is_set() or cancel.is_set()):
                    pcm_queue.put(("error", exc, None))
                stream_done.set()

        producer: threading.Thread | None = None
        if use_warm_client:
            submitted = self._edge_warm.submit(_async_warm_pull())
            if submitted is not None:
                warm_fut[0] = submitted
            else:
                use_warm_client = False
        if not use_warm_client:
            producer = threading.Thread(target=_producer_main, name="skynet-edge-stream", daemon=True)
            producer.start()

        def _join_producer(timeout: float = 1.0) -> None:
            if producer is not None:
                producer.join(timeout=timeout)
            else:
                stream_done.wait(timeout=timeout)

        prebuf = bytearray()
        rate: int | None = None
        eof = False
        fallback_needed = False
        scale = _edge_pcm_scale(gain)
        setter = getattr(cancel, "set_speech_level", None)

        try:
            # Phase 1: accumulate ~48 ms PCM prebuffer (2 MP3 frames, or full short phrase) before opening device.
            phase1_deadline = time.monotonic() + phase1_timeout
            while not eof:
                if cancel.is_set():
                    _abort_producer()
                    _join_producer(timeout=1.0)
                    return (False, False, None)
                if not prebuf and time.monotonic() >= phase1_deadline:
                    _abort_producer()
                    _join_producer(timeout=0.4)
                    return (False, True, TimeoutError("edge_first_chunk_timeout"))
                try:
                    kind, meta, payload = pcm_queue.get(timeout=0.015)
                except queue.Empty:
                    if stream_done.is_set():
                        eof = True
                        break
                    continue
                if kind == "pcm":
                    if rate is None and meta is not None:
                        rate = int(meta)
                        check(8000 <= rate <= 48000, "pcm")
                    prebuf.extend(payload)
                    if rate is not None:
                        prebuf_target = max(2, (int(rate * _EDGE_STREAM_PREBUF_S) * 2) & ~1)
                        if len(prebuf) >= prebuf_target:
                            break
                elif kind == "eof":
                    if rate is None and meta is not None:
                        rate = int(meta)
                    eof = True
                    break
                elif kind == "acm_error":
                    fallback_needed = True
                    break
                elif kind == "error":
                    _abort_producer()
                    _join_producer(timeout=1.0)
                    return (False, True, meta)

            if fallback_needed:
                deadline = time.monotonic() + 15.0
                while not stream_done.wait(0.02):
                    if cancel.is_set() or time.monotonic() >= deadline:
                        _abort_producer()
                        break
                _join_producer(timeout=1.0)
                if cancel.is_set():
                    return (False, False, None)
                if not mp3_accum:
                    return (False, True, ValueError("no_audio"))
                ok_fb = self._play_mp3_buffer_fallback(bytes(mp3_accum), cancel)
                if ok_fb and stream_completed[0] and cacheable and not cancel.is_set():
                    self._edge_cache.put(cache_key, bytes(mp3_accum), disk_dir=disk_dir)
                return (ok_fb, False, None)

            if cancel.is_set():
                _abort_producer()
                _join_producer(timeout=1.0)
                return (False, False, None)

            if rate is None or len(prebuf) < 2:
                _abort_producer()
                _join_producer(timeout=1.0)
                return (False, True, ValueError("no_audio"))

            chunk_bytes = max(2, (int(rate * 0.030) * 2) & ~1)
            try:
                raw_stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")
            except Exception:
                # Could not open RawOutputStream: finish downloading MP3 and fall back to MCI/MediaPlayer.
                deadline = time.monotonic() + 15.0
                while not stream_done.wait(0.02):
                    if cancel.is_set() or time.monotonic() >= deadline:
                        _abort_producer()
                        break
                _join_producer(timeout=1.0)
                if cancel.is_set():
                    return (False, False, None)
                ok_fb = self._play_mp3_buffer_fallback(bytes(mp3_accum), cancel)
                if ok_fb and stream_completed[0] and cacheable and not cancel.is_set():
                    self._edge_cache.put(cache_key, bytes(mp3_accum), disk_dir=disk_dir)
                return (ok_fb, False, None)

            # Phase 2: stream ~30 ms PCM chunks concurrently while producer downloads remaining MP3.
            stream_fault: BaseException | None = None
            first_written = False
            with device_stream(raw_stream) as out, playback(cancel):
                own_mixer_checked = self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                while True:
                    while len(prebuf) >= chunk_bytes or (eof and len(prebuf) >= 2):
                        if cancel.is_set():
                            break
                        take = chunk_bytes if len(prebuf) >= chunk_bytes else (len(prebuf) & ~1)
                        piece = bytes(prebuf[:take])
                        del prebuf[:take]
                        scaled = _scale_pcm16(piece, scale)
                        if cancel.is_set():
                            break
                        if setter:
                            setter(*pcm_level(scaled))
                        if not first_written:
                            first_written = True
                            if on_first_audio is not None:
                                on_first_audio(time.perf_counter())
                        out.write(scaled)
                        if not own_mixer_checked:
                            self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                            own_mixer_checked = True
                    if cancel.is_set():
                        _abort_producer()
                        out.abort(ignore_errors=False)
                        _join_producer(timeout=1.0)
                        return (False, False, None)
                    if eof:
                        break
                    try:
                        kind, meta, payload = pcm_queue.get(timeout=0.015)
                    except queue.Empty:
                        if stream_done.is_set():
                            eof = True
                        continue
                    if kind == "pcm":
                        prebuf.extend(payload)
                    elif kind == "eof":
                        eof = True
                    elif kind in ("error", "acm_error"):
                        stream_fault = meta
                        eof = True
                if stream_fault is not None:
                    out.abort(ignore_errors=False)
                    _abort_producer()
                    _join_producer(timeout=1.0)
                    return (False, False, stream_fault)
                out.stop(ignore_errors=False)

            _join_producer(timeout=1.0)
            if stream_completed[0] and cacheable and not cancel.is_set() and not acm_broken_flag[0] and mp3_accum:
                self._edge_cache.put(cache_key, bytes(mp3_accum), disk_dir=disk_dir)
            return (True, False, None)
        except BaseException:
            _abort_producer()
            _join_producer(timeout=1.0)
            raise

    def _play_pcm16_blocks(
        self,
        pcm: bytes,
        rate: int,
        gain: int,
        cancel,
        *,
        live_audio_heal: bool = True,
        on_first_audio=None,
    ) -> bool:
        import sounddevice as sd

        if cancel.is_set() or not pcm or len(pcm) < 2:
            return False
        scale = _edge_pcm_scale(gain)
        chunk_bytes = max(2, (int(rate * 0.030) * 2) & ~1)
        setter = getattr(cancel, "set_speech_level", None)
        first_written = False
        with device_stream(sd.RawOutputStream(samplerate=int(rate), channels=1, dtype="int16")) as out, playback(cancel):
            own_mixer_checked = self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
            pos = 0
            total = len(pcm) & ~1
            while pos < total and not cancel.is_set():
                piece = pcm[pos:pos + chunk_bytes]
                pos += chunk_bytes
                scaled = _scale_pcm16(piece, scale)
                if cancel.is_set():
                    break
                if setter:
                    setter(*pcm_level(scaled))
                if not first_written:
                    first_written = True
                    if on_first_audio is not None:
                        on_first_audio(time.perf_counter())
                out.write(scaled)
                if not own_mixer_checked:
                    self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                    own_mixer_checked = True
            if cancel.is_set():
                out.abort(ignore_errors=False)
                return False
            out.stop(ignore_errors=False)
        return True

    def _play_pcm16_stream(
        self,
        chunks_iter,
        gain: int,
        cancel,
        *,
        live_audio_heal: bool = True,
        on_first_audio=None,
        stats_out: dict | None = None,
    ) -> tuple[bool, int]:
        import sounddevice as sd

        if cancel.is_set():
            return (False, 0)
        scale = _edge_pcm_scale(gain)
        setter = getattr(cancel, "set_speech_level", None)
        count = 0
        out_cm = None
        play_cm = None
        out = None
        chunk_bytes = 1440
        own_mixer_checked = True
        first_written = False
        played_bytes = 0
        last_rate = 24000
        try:
            for pcm, rate in chunks_iter:
                if cancel.is_set():
                    if out is not None:
                        out.abort(ignore_errors=False)
                    return (False, count)
                if not pcm or len(pcm) < 2:
                    continue
                last_rate = int(rate)
                if out is None:
                    chunk_bytes = max(2, (int(rate * 0.030) * 2) & ~1)
                    out_cm = device_stream(sd.RawOutputStream(samplerate=int(rate), channels=1, dtype="int16"))
                    play_cm = playback(cancel)
                    out = out_cm.__enter__()
                    play_cm.__enter__()
                    own_mixer_checked = self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                count += 1
                pos = 0
                total = len(pcm) & ~1
                while pos < total and not cancel.is_set():
                    piece = pcm[pos:pos + chunk_bytes]
                    pos += chunk_bytes
                    scaled = _scale_pcm16(piece, scale)
                    if cancel.is_set():
                        break
                    if setter:
                        setter(*pcm_level(scaled))
                    if not first_written:
                        first_written = True
                        if on_first_audio is not None:
                            on_first_audio(time.perf_counter())
                    out.write(scaled)
                    played_bytes += len(piece)
                    if not own_mixer_checked:
                        self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                        own_mixer_checked = True
                if cancel.is_set():
                    out.abort(ignore_errors=False)
                    return (False, count)
            if out is not None:
                if cancel.is_set():
                    out.abort(ignore_errors=False)
                    return (False, count)
                out.stop(ignore_errors=False)
            return (count > 0, count)
        finally:
            if stats_out is not None:
                stats_out["played_bytes"] = played_bytes
                stats_out["sample_rate"] = last_rate
            if play_cm is not None:
                try:
                    play_cm.__exit__(None, None, None)
                except Exception:
                    pass
            if out_cm is not None:
                try:
                    out_cm.__exit__(None, None, None)
                except Exception:
                    pass

    def _consume_play_perf_ctx(self, perf_tracker=None, t_entry: float | None = None):
        tls = getattr(self, "_play_perf_tls", None)
        ctx = getattr(tls, "ctx", None) if tls is not None else None
        if tls is not None and ctx is not None:
            tls.ctx = None
        if perf_tracker is None and ctx is not None:
            perf_tracker = ctx[0]
        if t_entry is None and ctx is not None:
            t_entry = ctx[1]
        if perf_tracker is None:
            from .voice import take_pending_tts_perf

            perf_tracker = take_pending_tts_perf()
        t_start = float(t_entry) if t_entry is not None else time.perf_counter()
        return perf_tracker, t_start

    @staticmethod
    def _effective_tts_gain(options: dict) -> int:
        """Compute playback gain honoring `voice_register` (`× 0.78` in `night`) without mutating `options['gain']`."""
        base_gain = int(options.get("gain", 85))
        from .nlu.tts_local_v2 import (
            EXPERIMENTAL_VOICE_REGISTER_LOCKED,
            compute_effective_tts_gain_v2,
            resolve_effective_voice_register_v2,
        )

        if EXPERIMENTAL_VOICE_REGISTER_LOCKED:
            return base_gain
        if "voice_register" not in options:
            return base_gain

        reg_mode = str(options.get("voice_register") or "auto").strip().lower()
        game_hint = options.get("_game_active_hint")
        if game_hint is None:
            if reg_mode == "auto":
                from .nlu.reply_variants_v2 import detect_gaming_foreground, detect_running_game_process_v2

                game_active = bool(detect_gaming_foreground() or detect_running_game_process_v2())
            else:
                game_active = False
        else:
            game_active = bool(game_hint)
        eff_reg = resolve_effective_voice_register_v2(
            reg_mode,
            game_active=game_active,
            local_dt=options.get("_local_dt"),
        )
        return compute_effective_tts_gain_v2(base_gain, eff_reg)

    def _play_local_neural(
        self,
        text: str,
        options: dict,
        cancel,
        *,
        perf_tracker=None,
        t_entry: float | None = None,
    ) -> bool:
        """100% local Russian female neural TTS (Bank -> Disk Cache -> ESpeech FP16 Daemon -> Irina reserve).

        Zero Microsoft Edge cloud calls and zero male Ruslan fallback.
        """
        if cancel.is_set():
            return False
        from .nlu.tts_norm_ru import normalize_for_tts_ru

        perf, t_start = self._consume_play_perf_ctx(perf_tracker=perf_tracker, t_entry=t_entry)
        skill = options.get("speech_skill")
        sanitized = sanitize_for_cloud_tts(str(text or ""), skill)
        preview = sanitized[:120] + ("…" if len(sanitized) > 120 else "")
        acoustics = str(options.get("voice_acoustics") or "mainframe_hall").strip().lower()
        speed = int(options.get("speed", 100))
        gain = self._effective_tts_gain(options)
        disk_dir = self._cache_dir_for(options)
        live_audio_heal = bool(options.get("live_audio_heal", True))
        engine = self.local_neural_engine()

        # Step A: Instant pre-baked voice bank (< 2 ms) or sibling disk/RAM PCM cache
        hit = engine.lookup_instant(
            str(text or ""),
            skill=skill,
            acoustics=acoustics,
            speed=speed,
            disk_dir=disk_dir,
        )
        if hit is not None:
            src_tag, _norm_text, pcm, rate = hit
            ttfa_box: list[float] = []
            perf_src = "банк" if src_tag == "bank" else "кэш"

            def _on_first_hit(ts: float) -> None:
                ttfa_ms = max(0.0, (ts - t_start) * 1000.0)
                ttfa_box.append(ttfa_ms)
                if perf is not None:
                    perf.finish_tts(ttfa_ms=ttfa_ms, source=perf_src, wake_ms=0.0)
                    perf.emit()

            ok_hit = self._play_pcm16_blocks(
                pcm, rate, gain, cancel, live_audio_heal=live_audio_heal, on_first_audio=_on_first_hit
            )
            if ok_hit:
                ttfa_ms = ttfa_box[0] if ttfa_box else max(0.0, (time.perf_counter() - t_start) * 1000.0)
                dur_ms = (len(pcm) / max(1, int(rate) * 2)) * 1000.0
                label = "Скайнет · локальный банк" if src_tag == "bank" else "Скайнет · локальный кэш"
                trace_log("[TTS]", f"«{preview}» -> {label} (ttfa={ttfa_ms:.0f} мс, длит={dur_ms:.0f} мс)")
            return ok_hit

        # Step B: Dynamic sentence-streaming synthesis via local ESpeech-Skynet v2_3 daemon
        daemon_err: str = ""
        try:
            _norm_text, stream_iter = engine.stream_dynamic(
                str(text or ""),
                skill=skill,
                acoustics=acoustics,
                speed=speed,
                disk_dir=disk_dir,
                cancel=cancel,
            )
            ttfa_box_dyn: list[float] = []
            stream_stats: dict = {}

            def _on_first_dyn(ts: float) -> None:
                ttfa_ms = max(0.0, (ts - t_start) * 1000.0)
                ttfa_box_dyn.append(ttfa_ms)
                wake_ms = float(getattr(engine.daemon, "last_wake_ms", 0.0))
                was_waking = bool(getattr(engine.daemon, "last_was_waking", False))
                perf_src = "FP16 пробуждение" if was_waking else "FP16 тёплый"
                if perf is not None:
                    perf.finish_tts(ttfa_ms=ttfa_ms, source=perf_src, wake_ms=wake_ms)
                    perf.emit()

            ok_dyn, cnt = self._play_pcm16_stream(
                stream_iter,
                gain,
                cancel,
                live_audio_heal=live_audio_heal,
                on_first_audio=_on_first_dyn,
                stats_out=stream_stats,
            )
            if ok_dyn and cnt > 0:
                ttfa_ms = ttfa_box_dyn[0] if ttfa_box_dyn else max(0.0, (time.perf_counter() - t_start) * 1000.0)
                played_b = int(stream_stats.get("played_bytes") or 0)
                sr_used = max(1, int(stream_stats.get("sample_rate") or 24000))
                dur_ms = (played_b / (sr_used * 2)) * 1000.0
                trace_log("[TTS]", f"«{preview}» -> Скайнет · нейро-движок FP16 (ttfa={ttfa_ms:.0f} мс, длит={dur_ms:.0f} мс)")
                return True
            if cancel.is_set():
                return False
        except Exception as exc:
            if cancel.is_set():
                return False
            daemon_err = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__

        # Step C: Female local Windows reserve (Irina) — NEVER male Ruslan and NEVER cloud!
        norm_fallback = normalize_for_tts_ru(str(text or ""), skill=skill) or sanitized
        if len(norm_fallback) > 400:
            norm_fallback = norm_fallback[:399].rstrip() + "…"
        data = self.render(norm_fallback, "irina", speed, cancel=cancel)
        if cancel.is_set() or data is None:
            return False
        with wave.open(io.BytesIO(data), "rb") as wav:
            check(wav.getsampwidth() == 2 and wav.getnchannels() == 1, "pcm")
            rate = wav.getframerate()
            frames = wav.readframes(wav.getnframes())
        ttfa_box_fb: list[float] = []

        def _on_first_fb(ts: float) -> None:
            ttfa_ms = max(0.0, (ts - t_start) * 1000.0)
            ttfa_box_fb.append(ttfa_ms)
            if perf is not None:
                perf.finish_tts(ttfa_ms=ttfa_ms, source="Ирина", wake_ms=0.0)
                perf.emit()

        ok_fb = self._play_pcm16_blocks(
            frames, rate, gain, cancel, live_audio_heal=live_audio_heal, on_first_audio=_on_first_fb
        )
        if ok_fb:
            ttfa_ms = ttfa_box_fb[0] if ttfa_box_fb else max(0.0, (time.perf_counter() - t_start) * 1000.0)
            dur_ms = (len(frames) / max(1, int(rate) * 2)) * 1000.0
            suffix = f", fallback после ошибки демона: {daemon_err}" if daemon_err else ""
            trace_log("[TTS]", f"«{preview}» -> Ирина · локальный резерв (ttfa={ttfa_ms:.0f} мс, длит={dur_ms:.0f} мс{suffix})")
        return ok_fb

    def online(self,text,options,cancel,*,perf_tracker=None,t_entry: float | None = None):
        if cancel.is_set():
            return False
        if options.get("local_neural_tts") is True and options.get("voice", "edge") == "edge":
            if perf_tracker is not None or t_entry is not None:
                tls = getattr(self, "_play_perf_tls", None)
                if tls is None:
                    tls = threading.local()
                    self._play_perf_tls = tls
                tls.ctx = (perf_tracker, t_entry if t_entry is not None else time.perf_counter())
            return self._play_local_neural(text, options, cancel)
        import edge_tts

        perf, t_start = self._consume_play_perf_ctx(perf_tracker=perf_tracker, t_entry=t_entry)
        skill = options.get("speech_skill")
        sanitized = sanitize_for_cloud_tts(text, skill)
        preview = sanitized[:120] + ("…" if len(sanitized) > 120 else "")
        check(
            options.get("online_once")
            and (options.get("network") or options.get("edge_direct"))
            and len(sanitized)<=400,
            "online_consent",
        )
        rendered_text = edge_text(sanitized)
        comm_cls = getattr(edge_tts, "Communicate", None)
        has_stream_api = callable(getattr(comm_cls, "stream", None))
        use_streaming = bool(has_stream_api and get_msacm32() is not None and _sounddevice_available())
        if not use_streaming:
            ok_leg = self._online_legacy(edge_tts, rendered_text, options, cancel)
            if ok_leg:
                ms = (time.perf_counter() - t_start) * 1000.0
                if perf is not None:
                    perf.finish_tts(ttfa_ms=ms, source="Светлана", wake_ms=0.0)
                    perf.emit()
                trace_log("[TTS]", f"«{preview}» -> Светлана · облако (ttfa={ms:.0f} мс, длит=0 мс, legacy)")
            return ok_leg

        speed = int(options["speed"])
        gain = self._effective_tts_gain(options)
        disk_dir = self._cache_dir_for(options)
        cacheable = _is_edge_cacheable(sanitized, rendered_text, skill)
        cache_key = _edge_cache_key(speed, rendered_text) if cacheable else ""

        live_audio_heal = bool(options.get("live_audio_heal", True))
        if cacheable:
            cached_mp3 = self._edge_cache.get(cache_key, disk_dir=disk_dir)
            if cached_mp3 is not None:
                ttfa_edge_c: list[float] = []

                def _on_first_edge_cache(ts: float) -> None:
                    ttfa_ms = max(0.0, (ts - t_start) * 1000.0)
                    ttfa_edge_c.append(ttfa_ms)
                    if perf is not None:
                        perf.finish_tts(ttfa_ms=ttfa_ms, source="кэш", wake_ms=0.0)
                        perf.emit()

                try:
                    ok_cache = self._play_cached_mp3_acm(
                        cached_mp3, gain, cancel, live_audio_heal=live_audio_heal, on_first_audio=_on_first_edge_cache
                    )
                    if ok_cache:
                        total_ms = (time.perf_counter() - t_start) * 1000.0
                        ttfa_ms = ttfa_edge_c[0] if ttfa_edge_c else total_ms
                        dur_ms = max(0.0, total_ms - ttfa_ms)
                        trace_log("[TTS]", f"«{preview}» -> Светлана · кэш (ttfa={ttfa_ms:.0f} мс, длит={dur_ms:.0f} мс)")
                    return ok_cache
                except ValueError as exc:
                    if str(exc) in ("invalid_mp3_header", "pcm_decode"):
                        self._edge_cache.evict(cache_key, disk_dir=disk_dir)
                    else:
                        raise
                except Exception:
                    if cancel.is_set():
                        return False
                    ok_fb = self._play_mp3_buffer_fallback(cached_mp3, cancel)
                    if ok_fb:
                        ms = (time.perf_counter() - t_start) * 1000.0
                        if perf is not None:
                            perf.finish_tts(ttfa_ms=ms, source="кэш", wake_ms=0.0)
                            perf.emit()
                        trace_log("[TTS]", f"«{preview}» -> Светлана · кэш (ttfa={ms:.0f} мс, длит=0 мс)")
                    return ok_fb

        circuit_open = self._edge_circuit_is_open()
        if circuit_open:
            max_attempts = 1
            conn_t = _EDGE_CIRCUIT_PROBE_TIMEOUT_S
            audio_t = _EDGE_CIRCUIT_PROBE_TIMEOUT_S
            phase1_t = _EDGE_CIRCUIT_PROBE_TIMEOUT_S
        else:
            max_attempts = _EDGE_STREAM_ATTEMPTS
            conn_t = _EDGE_CONNECT_TIMEOUT_S
            audio_t = _EDGE_FIRST_AUDIO_AFTER_SSML_S
            phase1_t = _EDGE_PHASE1_DEADLINE_S

        last_err: BaseException | None = None
        for attempt in range(max_attempts):
            if cancel.is_set():
                return False
            if attempt > 0 and cancel.wait(_EDGE_STREAM_RETRY_PAUSE_S):
                return False
            ttfa_edge_s: list[float] = []

            def _on_first_edge_stream(ts: float) -> None:
                ttfa_ms = max(0.0, (ts - t_start) * 1000.0)
                ttfa_edge_s.append(ttfa_ms)
                if perf is not None:
                    perf.finish_tts(ttfa_ms=ttfa_ms, source="Светлана", wake_ms=0.0)
                    perf.emit()

            played, allow_retry, err = self._online_stream_attempt(
                edge_tts,
                rendered_text,
                speed,
                gain,
                cancel,
                cacheable=cacheable,
                cache_key=cache_key,
                disk_dir=disk_dir,
                allow_warm=(attempt == 0),
                connect_timeout_s=conn_t,
                first_audio_after_ssml_s=audio_t,
                phase1_deadline_s=phase1_t,
                live_audio_heal=live_audio_heal,
                on_first_audio=_on_first_edge_stream,
            )
            if err is None:
                if played:
                    total_ms = (time.perf_counter() - t_start) * 1000.0
                    ttfa_ms = ttfa_edge_s[0] if ttfa_edge_s else total_ms
                    dur_ms = max(0.0, total_ms - ttfa_ms)
                    trace_log("[TTS]", f"«{preview}» -> Светлана · облако (ttfa={ttfa_ms:.0f} мс, длит={dur_ms:.0f} мс, попытка {attempt + 1})")
                return played
            if cancel.is_set():
                return False
            last_err = err
            if not allow_retry:
                raise err
        if last_err is not None:
            if not cancel.is_set():
                self._open_edge_circuit(_EDGE_CIRCUIT_OPEN_S)
            raise last_err
        return False

    def play(self,text,options,cancel):
        self.close_dictation_session()
        if cancel.is_set():
            return False
        from .voice import take_pending_tts_perf

        t_start = time.perf_counter()
        perf = take_pending_tts_perf()
        tls = getattr(self, "_play_perf_tls", None)
        if tls is None:
            tls = threading.local()
            self._play_perf_tls = tls
        tls.ctx = (perf, t_start)
        sanitized_preview = sanitize_for_cloud_tts(str(text or ""), options.get("speech_skill"))
        preview = sanitized_preview[:120] + ("…" if len(sanitized_preview) > 120 else "")
        fallback_reason: str | None = None
        try:
            if options["voice"]=="edge":
                if options.get("local_neural_tts") is True:
                    return self._play_local_neural(text, options, cancel)
                if options.get("online_once") and (options.get("network") or options.get("edge_direct")):
                    circuit_was_open = self._edge_circuit_is_open()
                    try:
                        return self.online(text,options,cancel)
                    except Exception as exc:
                        if str(exc)=="playback_close":
                            raise
                        if cancel.is_set():
                            return False
                        err_desc = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
                        if circuit_was_open or self._edge_circuit_is_open():
                            fallback_reason = f"{err_desc}; открыт Circuit Breaker"
                        else:
                            fallback_reason = err_desc
                else:
                    fallback_reason = "отсутствует разрешение сети/edge_direct"
                if options.get("modern_female_fallback") is True:
                    trace_log(
                        "[TTS]",
                        f"«{preview}» -> Светлана недоступна ({fallback_reason}) -> переход на локальный голос Скайнет",
                    )
                    tls.ctx = (perf, t_start)
                    return self._play_local_neural(text, options, cancel)
                options = dict(options,voice="ruslan")
        finally:
            tls.ctx = None
        import sounddevice as sd
        data = self.render(text,options["voice"],options["speed"],cancel=cancel)
        if cancel.is_set() or data is None:
            return False
        setter = getattr(cancel,"set_speech_level",None)
        ttfa_ms = 0.0
        played_frames = 0
        rate = 22050
        with wave.open(io.BytesIO(data),"rb") as wav:
            check(wav.getsampwidth()==2 and wav.getnchannels()==1,"pcm")
            rate = wav.getframerate()
            if cancel.is_set():
                return False
            live_audio_heal = bool(options.get("live_audio_heal", True))
            first_written = False
            v_label = {"ruslan": "Руслан", "irina": "Ирина", "pavel": "Павел"}.get(options["voice"], options["voice"])
            eff_gain = self._effective_tts_gain(options)
            with device_stream(sd.RawOutputStream(samplerate=rate,channels=1,dtype="int16")) as out, playback(cancel):
                own_mixer_checked = self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                while not cancel.is_set() and (raw:=wav.readframes(rate//20)):
                    samples = array.array("h",raw)
                    chunk = array.array("h",(int(s*eff_gain/100) for s in samples))
                    if cancel.is_set():
                        break
                    if setter:
                        setter(*pcm_level(chunk.tobytes()))
                    if not first_written:
                        first_written = True
                        ttfa_ms = max(0.0, (time.perf_counter() - t_start) * 1000.0)
                        if perf is not None:
                            perf.finish_tts(ttfa_ms=ttfa_ms, source=v_label, wake_ms=0.0)
                            perf.emit()
                    out.write(chunk)
                    played_frames += len(samples)
                    if not own_mixer_checked:
                        self._maybe_heal_own_mixer(out, enabled=live_audio_heal)
                        own_mixer_checked = True
                if cancel.is_set():
                    out.abort(ignore_errors=False)
                    return False
                out.stop(ignore_errors=False)
        dur_ms = (played_frames / max(1, int(rate))) * 1000.0
        if fallback_reason is not None:
            trace_log("[TTS]", f"«{preview}» -> Руслан · фолбэк (ttfa={ttfa_ms:.0f} мс, длит={dur_ms:.0f} мс, причина: {fallback_reason})")
        else:
            trace_log("[TTS]", f"«{preview}» -> {v_label} (ttfa={ttfa_ms:.0f} мс, длит={dur_ms:.0f} мс)")
        return True
