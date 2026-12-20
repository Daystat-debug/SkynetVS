"""Thread-safe per-session WASAPI audio ducking via pycaw/comtypes ISimpleAudioVolume.

Safety invariants:
- Never touches system Master Volume (IAudioEndpointVolume / GetSpeakers), avoiding any
  interference or output_changed faults with VOLUME_*, MUTE/UNMUTE, and AUDIO_OUTPUT_*.
- Strictly excludes SkynetVS's own PID, system PID <= 0, and all child/helper PIDs.
- Proportional attenuation (target = round(current * 0.22, 4)) only for unmuted foreign
  sessions with current > 0.02 (never amplifies quiet apps).
- Smooth 4-step restore (~168 ms) that preserves external volume edits made during speech
  (abs(observed - ducked_target) > 0.04).
- Atomic duck_state.json persistence in sibling runtime-<profile> folder for crash recovery,
  cleaned on restore() and atexit via weak references (zero retained Desktop references).
"""
from __future__ import annotations

import atexit
from contextlib import contextmanager
import json
import os
from pathlib import Path
import threading
import time
import weakref

import psutil

from .profile import token

DUCK_FACTOR = 0.22
MIN_DUCK_VOLUME = 0.02
EXTERNAL_CHANGE_TOLERANCE = 0.04
DEFAULT_FADE_STEPS = 4
DEFAULT_FADE_DURATION_S = 0.168
_RPC_E_CHANGED_MODE = (-2147417850, 0x80010106)
_EXCLUDED_HELPER_EXES = frozenset({
    "piper.exe",
    "powershell.exe",
    "pwsh.exe",
    "skynetvs.exe",
    "conhost.exe",
    "media_check.exe",
    "ffmpeg.exe",
})

_LIVE_DUCKERS: weakref.WeakSet[AudioDucker] = weakref.WeakSet()


def _atexit_restore_all() -> None:
    for ducker in list(_LIVE_DUCKERS):
        try:
            ducker.restore(instant=True)
        except Exception:
            pass


atexit.register(_atexit_restore_all)


class AudioDucker:
    """Thread-safe proportional per-session WASAPI background audio ducker."""

    DUCK_FACTOR = DUCK_FACTOR
    MIN_DUCK_VOLUME = MIN_DUCK_VOLUME
    EXTERNAL_CHANGE_TOLERANCE = EXTERNAL_CHANGE_TOLERANCE

    def __init__(
        self,
        *,
        state_path: Path | None = None,
        sessions_provider=None,
        own_pid: int | None = None,
        child_pids_provider=None,
        co_init=None,
        co_uninit=None,
        fade_steps: int = DEFAULT_FADE_STEPS,
        fade_duration_s: float = DEFAULT_FADE_DURATION_S,
        sleep_fn=time.sleep,
    ):
        self._lock = threading.RLock()
        self._state_path = Path(state_path) if state_path is not None else None
        self._custom_provider = sessions_provider is not None
        self._sessions_provider = sessions_provider
        self._own_pid = os.getpid() if own_pid is None else int(own_pid)
        self._child_pids_provider = child_pids_provider
        self._extra_excluded_pids: set[int] = set()
        self._co_init = co_init
        self._co_uninit = co_uninit
        self._fade_steps = max(1, int(fade_steps))
        self._fade_duration_s = max(0.0, float(fade_duration_s))
        self._sleep_fn = sleep_fn
        self._ducked: dict[str, dict[str, object]] = {}
        self._active = False
        self._duck_requested = threading.Event()
        self._restore_thread: threading.Thread | None = None
        _LIVE_DUCKERS.add(self)

    @property
    def has_custom_provider(self) -> bool:
        return self._custom_provider

    @property
    def state_path(self) -> Path | None:
        return self._state_path

    @property
    def is_active(self) -> bool:
        with self._lock:
            return bool(self._active or self._ducked)

    def snapshot(self) -> list[dict[str, object]]:
        with self._lock:
            return [dict(v) for v in self._ducked.values()]

    def register_child_pid(self, pid: int) -> None:
        if type(pid) is int and pid > 0:
            with self._lock:
                self._extra_excluded_pids.add(pid)

    def unregister_child_pid(self, pid: int) -> None:
        if type(pid) is int:
            with self._lock:
                self._extra_excluded_pids.discard(pid)

    @contextmanager
    def _com_scope(self):
        co_init = self._co_init
        co_uninit = self._co_uninit
        if co_init is None or co_uninit is None:
            try:
                import comtypes

                if co_init is None:
                    co_init = comtypes.CoInitialize
                if co_uninit is None:
                    co_uninit = comtypes.CoUninitialize
            except Exception:
                co_init = None
                co_uninit = None

        need_uninit = False
        if callable(co_init):
            try:
                co_init()
                need_uninit = True
            except OSError as exc:
                if getattr(exc, "winerror", None) not in _RPC_E_CHANGED_MODE:
                    raise
        try:
            yield
        finally:
            if need_uninit and callable(co_uninit):
                try:
                    co_uninit()
                except Exception:
                    pass

    def _excluded_pids(self) -> set[int]:
        excluded = {self._own_pid} | set(self._extra_excluded_pids)
        if callable(self._child_pids_provider):
            try:
                for p in self._child_pids_provider() or ():
                    excluded.add(int(p))
            except Exception:
                pass
        else:
            try:
                proc = psutil.Process(self._own_pid)
                for child in proc.children(recursive=True):
                    try:
                        cname = str(child.name() or "").casefold()
                        if cname in _EXCLUDED_HELPER_EXES:
                            excluded.add(int(child.pid))
                    except (psutil.Error, OSError, ValueError):
                        continue
            except (psutil.Error, OSError, ValueError):
                pass
        return excluded

    def _get_sessions(self) -> list:
        if self._sessions_provider is not None:
            return list(self._sessions_provider() or ())
        from pycaw.pycaw import AudioUtilities

        return list(AudioUtilities.GetAllSessions() or ())

    @staticmethod
    def _session_identity(session, idx: int) -> tuple[int, str, str]:
        try:
            raw_pid = getattr(session, "ProcessId", 0)
            pid = int(raw_pid or 0)
        except (TypeError, ValueError):
            pid = 0
        inst_id = str(getattr(session, "InstanceIdentifier", "") or "").strip()
        stream_id = str(getattr(session, "Identifier", "") or "").strip()
        if inst_id:
            session_key = f"{pid}:{inst_id}"
            persist_id = inst_id
        elif stream_id:
            session_key = f"{pid}:{stream_id}"
            persist_id = stream_id
        else:
            session_key = f"{pid}:idx-{idx}"
            persist_id = f"pid:{pid}"
        return pid, session_key, persist_id

    def _write_state_file_locked(self) -> None:
        if self._state_path is None:
            return
        if not self._ducked:
            self._clear_state_file_locked()
            return
        parent = self._state_path.parent
        tmp: Path | None = None
        try:
            parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "owner_pid": self._own_pid,
                "ts": round(time.time(), 3),
                "sessions": list(self._ducked.values()),
            }
            tmp = self._state_path.with_name(f".duck_state.{token()[:12]}.tmp")
            with tmp.open("x", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._state_path)
        except OSError:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _clear_state_file_locked(self) -> None:
        if self._state_path is None:
            return
        try:
            self._state_path.unlink(missing_ok=True)
        except OSError:
            pass

    def duck(self) -> int:
        """Proportionally attenuate eligible foreign audio sessions and hold ducking state."""
        self._duck_requested.set()
        with self._lock:
            self._duck_requested.clear()
            self._active = True
            try:
                with self._com_scope():
                    excluded = self._excluded_pids()
                    sessions = self._get_sessions()
                    staged: list[tuple[str, object, dict[str, object], bool]] = []
                    now_ts = round(time.time(), 3)
                    for idx, sess in enumerate(sessions):
                        pid, session_key, persist_id = self._session_identity(sess, idx)
                        if pid <= 0 or pid in excluded:
                            continue
                        vol = getattr(sess, "SimpleAudioVolume", None)
                        if vol is None:
                            continue
                        try:
                            if bool(vol.GetMute()):
                                continue
                            current = float(vol.GetMasterVolume())
                        except Exception:
                            continue
                        if session_key in self._ducked:
                            existing = self._ducked[session_key]
                            orig = float(existing["original_volume"])
                            last_duck = float(existing["ducked_volume"])
                            want_duck = max(0.0, min(1.0, round(orig * self.DUCK_FACTOR, 4)))
                            if (
                                want_duck != last_duck
                                and want_duck < current
                                and abs(current - last_duck) <= self.EXTERNAL_CHANGE_TOLERANCE
                            ):
                                updated = dict(existing, ducked_volume=want_duck, ts=now_ts)
                                staged.append((session_key, vol, updated, True))
                            continue
                        if current <= self.MIN_DUCK_VOLUME:
                            continue
                        target = max(0.0, min(1.0, round(current * self.DUCK_FACTOR, 4)))
                        if target >= current:
                            continue
                        rec: dict[str, object] = {
                            "pid": pid,
                            "session_id": session_key,
                            "identifier": persist_id,
                            "original_volume": round(current, 4),
                            "ducked_volume": target,
                            "ts": now_ts,
                        }
                        staged.append((session_key, vol, rec, False))

                    if staged:
                        prev_map = {k: dict(v) for k, v in self._ducked.items()}
                        for session_key, _vol, rec, _was_existing in staged:
                            self._ducked[session_key] = rec
                        self._write_state_file_locked()
                        failed = False
                        for session_key, vol, rec, was_existing in staged:
                            try:
                                vol.SetMasterVolume(float(rec["ducked_volume"]), None)
                            except Exception:
                                failed = True
                                if was_existing and session_key in prev_map:
                                    self._ducked[session_key] = prev_map[session_key]
                                else:
                                    self._ducked.pop(session_key, None)
                        if failed:
                            self._write_state_file_locked()
            except Exception:
                pass
            return len(self._ducked)

    def _match_live_session(self, entry: dict[str, object], indexed: list[tuple[int, str, str, object]]):
        want_pid = int(entry.get("pid") or 0)
        want_key = str(entry.get("session_id") or "")
        want_ident = str(entry.get("identifier") or "")
        for pid, session_key, persist_id, sess in indexed:
            if pid == want_pid and session_key == want_key:
                return sess
        for pid, _session_key, persist_id, sess in indexed:
            if pid == want_pid and want_ident and persist_id == want_ident:
                return sess
        return None

    def restore(self, *, instant: bool = False) -> int:
        """Smoothly restore ducked sessions in 3-4 steps (~168 ms), skipping external volume edits."""
        with self._lock:
            if not instant and self._duck_requested.is_set():
                return 0
            if not self._ducked:
                self._active = False
                self._clear_state_file_locked()
                return 0

            restored_count = 0
            preempted = False
            try:
                with self._com_scope():
                    excluded = self._excluded_pids()
                    sessions = self._get_sessions()
                    indexed: list[tuple[int, str, str, object]] = []
                    for idx, sess in enumerate(sessions):
                        pid, session_key, persist_id = self._session_identity(sess, idx)
                        if pid > 0 and pid not in excluded:
                            indexed.append((pid, session_key, persist_id, sess))

                    ramp: list[list[object]] = []
                    for key, entry in list(self._ducked.items()):
                        sess = self._match_live_session(entry, indexed)
                        if sess is None:
                            continue
                        vol = getattr(sess, "SimpleAudioVolume", None)
                        if vol is None:
                            continue
                        try:
                            if bool(vol.GetMute()):
                                continue
                            observed = float(vol.GetMasterVolume())
                        except Exception:
                            continue
                        ducked_target = float(entry["ducked_volume"])
                        if abs(observed - ducked_target) > self.EXTERNAL_CHANGE_TOLERANCE:
                            continue
                        orig = max(0.0, min(1.0, float(entry["original_volume"])))
                        ramp.append([key, vol, observed, orig, observed])

                    if ramp:
                        steps = (
                            1
                            if (instant or self._fade_steps <= 1 or self._fade_duration_s <= 0.0)
                            else self._fade_steps
                        )
                        step_sleep = 0.0 if steps <= 1 else (self._fade_duration_s / steps)
                        for step_idx in range(1, steps + 1):
                            if not instant and self._duck_requested.is_set():
                                preempted = True
                                break
                            if step_sleep > 0.0:
                                self._sleep_fn(step_sleep)
                                if not instant and self._duck_requested.is_set():
                                    preempted = True
                                    break
                            frac = step_idx / steps
                            for item in ramp:
                                r_key, vol, start_v, orig_v, last_v = item
                                if vol is None:
                                    continue
                                try:
                                    if step_idx > 1:
                                        if bool(vol.GetMute()):
                                            item[1] = None
                                            continue
                                        cur_obs = float(vol.GetMasterVolume())
                                        if abs(cur_obs - float(last_v)) > self.EXTERNAL_CHANGE_TOLERANCE:
                                            item[1] = None
                                            continue
                                    new_v = (
                                        float(orig_v)
                                        if step_idx == steps
                                        else round(float(start_v) + (float(orig_v) - float(start_v)) * frac, 4)
                                    )
                                    vol.SetMasterVolume(float(new_v), None)
                                    item[4] = new_v
                                    if step_idx == steps:
                                        restored_count += 1
                                except Exception:
                                    item[1] = None
                        if preempted:
                            for item in ramp:
                                r_key = str(item[0])
                                last_v = float(item[4])
                                if r_key in self._ducked:
                                    self._ducked[r_key]["ducked_volume"] = round(last_v, 4)
            except Exception:
                pass

            if preempted:
                self._write_state_file_locked()
            else:
                self._ducked.clear()
                self._active = False
                self._clear_state_file_locked()
            return restored_count

    def restore_async(self) -> None:
        """Run smooth restore on a background daemon thread without blocking the Qt UI loop."""
        with self._lock:
            if not self._ducked and not self._active:
                self._clear_state_file_locked()
                return
            t = self._restore_thread
            if t is not None and t.is_alive():
                return
            worker = threading.Thread(
                target=self.restore,
                kwargs={"instant": False},
                name="skynet-audio-unduck",
                daemon=True,
            )
            self._restore_thread = worker
            worker.start()

    def wait_idle(self, timeout: float = 2.0) -> None:
        t = self._restore_thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=max(0.0, float(timeout)))

    def recover_from_disk(self) -> int:
        """Recover foreign sessions left ducked by an abnormal previous termination."""
        with self._lock:
            if self._state_path is None or not self._state_path.is_file():
                return 0
            try:
                doc = json.loads(self._state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                self._clear_state_file_locked()
                return 0
            saved_list = doc.get("sessions") if isinstance(doc, dict) else None
            if not isinstance(saved_list, list) or not saved_list:
                self._clear_state_file_locked()
                return 0

            recovered = 0
            try:
                with self._com_scope():
                    excluded = self._excluded_pids()
                    sessions = self._get_sessions()
                    indexed: list[tuple[int, str, str, object]] = []
                    for idx, sess in enumerate(sessions):
                        pid, session_key, persist_id = self._session_identity(sess, idx)
                        if pid > 0 and pid not in excluded:
                            indexed.append((pid, session_key, persist_id, sess))

                    for entry in saved_list:
                        if not isinstance(entry, dict):
                            continue
                        try:
                            orig = float(entry["original_volume"])
                            ducked_target = float(entry["ducked_volume"])
                        except (KeyError, TypeError, ValueError):
                            continue
                        if not (0.0 <= orig <= 1.0 and 0.0 <= ducked_target <= 1.0):
                            continue
                        sess = self._match_live_session(entry, indexed)
                        if sess is None:
                            continue
                        vol = getattr(sess, "SimpleAudioVolume", None)
                        if vol is None:
                            continue
                        try:
                            if bool(vol.GetMute()):
                                continue
                            observed = float(vol.GetMasterVolume())
                            if abs(observed - ducked_target) > self.EXTERNAL_CHANGE_TOLERANCE:
                                continue
                            vol.SetMasterVolume(float(orig), None)
                            recovered += 1
                        except Exception:
                            continue
            except Exception:
                pass
            self._clear_state_file_locked()
            return recovered
