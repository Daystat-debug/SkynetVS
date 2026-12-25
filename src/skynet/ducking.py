"""Thread-safe per-session WASAPI audio ducking via pycaw/comtypes ISimpleAudioVolume.

Safety invariants:
- Never touches system Master Volume (IAudioEndpointVolume / GetSpeakers), avoiding any
  interference or output_changed faults with VOLUME_*, MUTE/UNMUTE, and AUDIO_OUTPUT_*.
- Strictly excludes SkynetVS's own PID, system PID <= 0, Windows System Sounds sessions
  (IsSystemSoundsSession() == 0, audiosrv.dll / @%SystemRoot%, svchost.exe, audiodg.exe),
  and ANY helper/assistant process matching _EXCLUDED_HELPER_EXES (even independent external
  SkynetVS.exe instances).
- Anti-ratchet persistent app_key memory (_pending_apps in duck_state.json, TTL 86400 s)
  prevents Windows registry volume compounding (1.0 -> 0.22 -> 0.048 -> 0.01) when a player
  or Electron renderer closes or respawns with a new PID while ducked.
- Proportional attenuation (target = round(current * 0.22, 4)) only for unmuted foreign
  sessions with current > 0.02 (never amplifies quiet apps).
- Smooth 4-step restore (~168 ms) that preserves external volume edits made during speech
  (abs(observed - ducked_target) > 0.04), plus instant restore_before_app_close() before
  CLOSE_APP / CLOSE_ACTIVE_WINDOW and heal_own_session_volume() for our own WASAPI channel.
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
PENDING_APP_TTL_S = 86400.0
OWN_SESSION_MIN_VOLUME = 0.25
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
_EXCLUDED_SYSTEM_EXES = frozenset({
    "svchost.exe",
    "audiodg.exe",
})
_EXCLUDED_SESSION_EXES = _EXCLUDED_HELPER_EXES | _EXCLUDED_SYSTEM_EXES

_LIVE_DUCKERS: weakref.WeakSet[AudioDucker] = weakref.WeakSet()


def _atexit_restore_all() -> None:
    for ducker in list(_LIVE_DUCKERS):
        try:
            ducker.restore(instant=True)
        except Exception:
            pass


atexit.register(_atexit_restore_all)


@contextmanager
def _com_scope_ctx(*, co_init=None, co_uninit=None):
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


def _normalize_exe_name(raw: object) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    return os.path.basename(text).strip().casefold()


def _normalize_exe_path(raw: object) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    return os.path.normcase(os.path.normpath(text)).casefold()


def _is_system_sounds_session(session) -> bool:
    for obj in (session, getattr(session, "_ctl", None)):
        if obj is None:
            continue
        fn = getattr(obj, "IsSystemSoundsSession", None)
        if callable(fn):
            try:
                rc = fn()
                if not isinstance(rc, bool) and int(rc) == 0:
                    return True
            except Exception:
                pass
    try:
        proc = getattr(session, "Process", None)
    except Exception:
        proc = None
    if proc is None:
        try:
            disp = str(getattr(session, "DisplayName", "") or "").strip().casefold()
        except Exception:
            disp = ""
        if disp and ("audiosrv.dll" in disp or "@%systemroot%" in disp):
            return True
    return False


def _session_process_info(session, pid: int) -> tuple[str, str]:
    exe_name = ""
    exe_path = ""
    proc = None
    try:
        proc = getattr(session, "Process", None)
    except Exception:
        proc = None
    if proc is None and pid > 0:
        try:
            proc = psutil.Process(pid)
        except (psutil.Error, OSError, ValueError, TypeError):
            proc = None
    if proc is not None:
        name_attr = getattr(proc, "name", None)
        if callable(name_attr):
            try:
                exe_name = _normalize_exe_name(name_attr())
            except (psutil.Error, OSError, ValueError, TypeError, AttributeError):
                pass
        elif isinstance(name_attr, str) and name_attr.strip():
            exe_name = _normalize_exe_name(name_attr)
        exe_attr = getattr(proc, "exe", None)
        if callable(exe_attr):
            try:
                exe_path = _normalize_exe_path(exe_attr())
            except (psutil.Error, OSError, ValueError, TypeError, AttributeError):
                pass
        elif isinstance(exe_attr, str) and exe_attr.strip():
            exe_path = _normalize_exe_path(exe_attr)
        if not exe_name and exe_path:
            exe_name = _normalize_exe_name(exe_path)
    return exe_name, exe_path


def _compute_app_key(exe_name: str, exe_path: str, persist_id: str) -> str:
    if exe_path:
        return exe_path
    if exe_name:
        return exe_name
    return persist_id


def _heal_own_session_volume_detailed(
    *,
    own_pid: int | None = None,
    sessions_provider=None,
    co_init=None,
    co_uninit=None,
    min_volume: float = OWN_SESSION_MIN_VOLUME,
) -> tuple[bool, bool]:
    """Inspect WASAPI sessions for own_pid; unmute & raise to 100% if muted or < min_volume."""
    target_pid = os.getpid() if own_pid is None else int(own_pid)
    if target_pid <= 0:
        return (False, False)
    threshold = max(0.0, min(1.0, float(min_volume)))
    found = False
    healed = False
    try:
        with _com_scope_ctx(co_init=co_init, co_uninit=co_uninit):
            if sessions_provider is not None:
                sessions = list(sessions_provider() or ())
            else:
                from pycaw.pycaw import AudioUtilities

                sessions = list(AudioUtilities.GetAllSessions() or ())
            for sess in sessions:
                try:
                    pid = int(getattr(sess, "ProcessId", 0) or 0)
                except (TypeError, ValueError):
                    continue
                if pid != target_pid:
                    continue
                vol = getattr(sess, "SimpleAudioVolume", None)
                if vol is None:
                    continue
                found = True
                try:
                    muted = bool(vol.GetMute())
                    current = float(vol.GetMasterVolume())
                except Exception:
                    continue
                if muted or current < threshold:
                    try:
                        set_mute = getattr(vol, "SetMute", None)
                        if callable(set_mute):
                            set_mute(0, None)
                        vol.SetMasterVolume(1.0, None)
                        healed = True
                    except Exception:
                        continue
    except Exception:
        return (found, healed)
    if healed:
        try:
            from .voice import trace_log

            trace_log("[TTS]", "автовосстановление канала SkynetVS в микшере Windows -> 100%")
        except Exception:
            pass
    return (found, healed)


def heal_own_session_volume(
    *,
    own_pid: int | None = None,
    sessions_provider=None,
    co_init=None,
    co_uninit=None,
    min_volume: float = OWN_SESSION_MIN_VOLUME,
) -> bool:
    """Ensure our own process WASAPI mixer channel is unmuted and >= 25% (raises to 100%)."""
    _found, healed = _heal_own_session_volume_detailed(
        own_pid=own_pid,
        sessions_provider=sessions_provider,
        co_init=co_init,
        co_uninit=co_uninit,
        min_volume=min_volume,
    )
    return healed


class AudioDucker:
    """Thread-safe proportional per-session WASAPI background audio ducker."""

    DUCK_FACTOR = DUCK_FACTOR
    MIN_DUCK_VOLUME = MIN_DUCK_VOLUME
    EXTERNAL_CHANGE_TOLERANCE = EXTERNAL_CHANGE_TOLERANCE
    PENDING_APP_TTL_S = PENDING_APP_TTL_S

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
        hold_recheck_s: float = 0.26,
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
        self._hold_predicate = None
        self._hold_recheck_s = max(0.02, float(hold_recheck_s))
        self._hold_recheck_timer: threading.Timer | None = None
        self._duck_gen: int = 0
        self._ducked: dict[str, dict[str, object]] = {}
        self._pending_apps: dict[str, dict[str, object]] = {}
        self._pending_loaded = False
        self._active = False
        self._duck_requested = threading.Event()
        self._restore_thread: threading.Thread | None = None
        _LIVE_DUCKERS.add(self)

    def set_hold_predicate(self, predicate) -> None:
        with self._lock:
            self._hold_predicate = predicate if callable(predicate) else None

    def _is_hold_active(self) -> bool:
        with self._lock:
            pred = self._hold_predicate
        if pred is None:
            return False
        try:
            return bool(pred())
        except Exception:
            return False

    def _cancel_hold_recheck_locked(self) -> None:
        timer = self._hold_recheck_timer
        self._hold_recheck_timer = None
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass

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

    def pending_snapshot(self) -> dict[str, dict[str, object]]:
        with self._lock:
            return {k: dict(v) for k, v in self._pending_apps.items()}

    def register_child_pid(self, pid: int) -> None:
        if type(pid) is int and pid > 0:
            with self._lock:
                self._extra_excluded_pids.add(pid)

    def unregister_child_pid(self, pid: int) -> None:
        if type(pid) is int:
            with self._lock:
                self._extra_excluded_pids.discard(pid)

    def heal_own_session_volume(self, *, min_volume: float = OWN_SESSION_MIN_VOLUME) -> bool:
        return heal_own_session_volume(
            own_pid=self._own_pid,
            sessions_provider=self._sessions_provider,
            co_init=self._co_init,
            co_uninit=self._co_uninit,
            min_volume=min_volume,
        )

    @contextmanager
    def _com_scope(self):
        with _com_scope_ctx(co_init=self._co_init, co_uninit=self._co_uninit):
            yield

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

    @staticmethod
    def _inspect_session(
        session,
        pid: int,
        persist_id: str,
        excluded_pids: set[int],
    ) -> tuple[bool, str, str]:
        if pid <= 0 or pid in excluded_pids:
            return (True, "", "")
        if _is_system_sounds_session(session):
            return (True, "", "")
        exe_name, exe_path = _session_process_info(session, pid)
        if exe_name in _EXCLUDED_SESSION_EXES:
            return (True, "", exe_name)
        app_key = _compute_app_key(exe_name, exe_path, persist_id)
        return (False, app_key, exe_name)

    def _index_live_sessions(
        self,
        sessions: list,
        excluded_pids: set[int],
    ) -> list[tuple[int, str, str, str, str, object]]:
        indexed: list[tuple[int, str, str, str, str, object]] = []
        for idx, sess in enumerate(sessions):
            pid, session_key, persist_id = self._session_identity(sess, idx)
            is_excl, app_key, exe_name = self._inspect_session(sess, pid, persist_id, excluded_pids)
            if not is_excl:
                indexed.append((pid, session_key, persist_id, app_key, exe_name, sess))
        return indexed

    @classmethod
    def _sanitize_pending_entry(cls, raw: object, now_ts: float) -> dict[str, object] | None:
        if not isinstance(raw, dict):
            return None
        try:
            orig = float(raw["original_volume"])
            ducked = float(raw["ducked_volume"])
            ts = float(raw["ts"])
        except (KeyError, TypeError, ValueError):
            return None
        if not (0.0 <= orig <= 1.0 and 0.0 <= ducked <= 1.0):
            return None
        age = now_ts - ts
        if age > cls.PENDING_APP_TTL_S or age < -300.0:
            return None
        entry: dict[str, object] = {
            "original_volume": round(orig, 4),
            "ducked_volume": round(ducked, 4),
            "ts": round(ts, 3),
        }
        exe_name = _normalize_exe_name(raw.get("exe_name", ""))
        if exe_name:
            entry["exe_name"] = exe_name
        return entry

    def _prune_pending_locked(self, now_ts: float | None = None) -> bool:
        now = time.time() if now_ts is None else float(now_ts)
        changed = False
        for key in list(self._pending_apps):
            cleaned = self._sanitize_pending_entry(self._pending_apps.get(key), now)
            if cleaned is None:
                self._pending_apps.pop(key, None)
                changed = True
            else:
                self._pending_apps[key] = cleaned
        return changed

    def _load_pending_from_disk_locked(self) -> None:
        if self._pending_loaded:
            return
        self._pending_loaded = True
        if self._state_path is None or not self._state_path.is_file():
            return
        try:
            doc = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(doc, dict):
            return
        raw_pending = doc.get("pending_apps")
        if not isinstance(raw_pending, dict):
            return
        now = time.time()
        for raw_key, raw_entry in raw_pending.items():
            key = str(raw_key or "").strip()
            if not key:
                continue
            cleaned = self._sanitize_pending_entry(raw_entry, now)
            if cleaned is not None and key not in self._pending_apps:
                self._pending_apps[key] = cleaned

    def _remember_pending_locked(
        self,
        app_key: str,
        *,
        orig: float,
        ducked: float,
        ts: float,
        exe_name: str = "",
    ) -> None:
        key = str(app_key or "").strip()
        if not key:
            return
        orig_c = max(0.0, min(1.0, round(float(orig), 4)))
        duck_c = max(0.0, min(1.0, round(float(ducked), 4)))
        prev = self._pending_apps.get(key)
        if prev is not None:
            try:
                orig_c = max(orig_c, float(prev["original_volume"]))
            except (KeyError, TypeError, ValueError):
                pass
        rec: dict[str, object] = {
            "original_volume": orig_c,
            "ducked_volume": duck_c,
            "ts": round(float(ts), 3),
        }
        norm_exe = _normalize_exe_name(exe_name) or (_normalize_exe_name(key) if key.endswith(".exe") else "")
        if norm_exe:
            rec["exe_name"] = norm_exe
        self._pending_apps[key] = rec

    def _find_pending_match_locked(self, app_key: str, exe_name: str) -> tuple[str | None, dict[str, object] | None]:
        if app_key and app_key in self._pending_apps:
            return app_key, self._pending_apps[app_key]
        if exe_name:
            matches = [
                k
                for k, v in self._pending_apps.items()
                if (
                    str(v.get("exe_name") or "").casefold() == exe_name
                    or (k.casefold().endswith(".exe") and _normalize_exe_name(k) == exe_name)
                )
            ]
            if len(matches) == 1:
                k = matches[0]
                return k, self._pending_apps[k]
        return None, None

    @staticmethod
    def _app_matches_pending(p_key: str, pend: dict[str, object], app_key: str, exe_name: str) -> bool:
        if app_key and app_key == p_key:
            return True
        if not exe_name:
            return False
        p_exe = str(pend.get("exe_name") or "").casefold()
        if p_exe and p_exe == exe_name:
            return True
        if p_key.casefold().endswith(".exe") and _normalize_exe_name(p_key) == exe_name:
            return True
        return False

    def _write_state_file_locked(self) -> None:
        self._prune_pending_locked()
        if self._state_path is None:
            return
        if not self._ducked and not self._pending_apps:
            self._clear_state_file_locked()
            return
        parent = self._state_path.parent
        tmp: Path | None = None
        try:
            parent.mkdir(parents=True, exist_ok=True)
            payload: dict[str, object] = {
                "version": 1,
                "owner_pid": self._own_pid,
                "ts": round(time.time(), 3),
                "sessions": list(self._ducked.values()),
            }
            if self._pending_apps:
                payload["pending_apps"] = {k: dict(v) for k, v in self._pending_apps.items()}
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
            self._duck_gen += 1
            self._cancel_hold_recheck_locked()
            self._active = True
            self._load_pending_from_disk_locked()
            self._prune_pending_locked()
            try:
                with self._com_scope():
                    excluded = self._excluded_pids()
                    sessions = self._get_sessions()
                    staged: list[tuple[str, object, dict[str, object], bool, bool]] = []
                    consumed_pending: set[str] = set()
                    now_ts = round(time.time(), 3)
                    for idx, sess in enumerate(sessions):
                        pid, session_key, persist_id = self._session_identity(sess, idx)
                        is_excl, app_key, exe_name = self._inspect_session(sess, pid, persist_id, excluded)
                        if is_excl:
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
                                staged.append((session_key, vol, updated, True, True))
                            continue

                        pend_key, pend = self._find_pending_match_locked(app_key, exe_name)
                        if pend is not None and pend_key is not None:
                            pend_orig = max(0.0, min(1.0, float(pend["original_volume"])))
                            pend_duck = max(0.0, min(1.0, float(pend["ducked_volume"])))
                            consumed_pending.add(pend_key)
                            if abs(current - pend_duck) <= self.EXTERNAL_CHANGE_TOLERANCE:
                                target = max(0.0, min(1.0, round(pend_orig * self.DUCK_FACTOR, 4)))
                                rec = {
                                    "pid": pid,
                                    "session_id": session_key,
                                    "identifier": persist_id,
                                    "app_key": app_key,
                                    "exe_name": exe_name,
                                    "original_volume": round(pend_orig, 4),
                                    "ducked_volume": target,
                                    "ts": now_ts,
                                }
                                need_set = abs(current - target) > 1e-4
                                staged.append((session_key, vol, rec, False, need_set))
                                continue

                        if current <= self.MIN_DUCK_VOLUME:
                            continue
                        target = max(0.0, min(1.0, round(current * self.DUCK_FACTOR, 4)))
                        if target >= current:
                            continue
                        rec = {
                            "pid": pid,
                            "session_id": session_key,
                            "identifier": persist_id,
                            "app_key": app_key,
                            "exe_name": exe_name,
                            "original_volume": round(current, 4),
                            "ducked_volume": target,
                            "ts": now_ts,
                        }
                        staged.append((session_key, vol, rec, False, True))

                    if staged or consumed_pending:
                        prev_map = {k: dict(v) for k, v in self._ducked.items()}
                        prev_pending = {k: dict(v) for k, v in self._pending_apps.items()}
                        for pk in consumed_pending:
                            self._pending_apps.pop(pk, None)
                        for session_key, _vol, rec, _was_existing, _need_set in staged:
                            self._ducked[session_key] = rec
                        self._write_state_file_locked()
                        failed = False
                        for session_key, vol, rec, was_existing, need_set in staged:
                            if not need_set:
                                continue
                            try:
                                vol.SetMasterVolume(float(rec["ducked_volume"]), None)
                            except Exception:
                                failed = True
                                if was_existing and session_key in prev_map:
                                    self._ducked[session_key] = prev_map[session_key]
                                else:
                                    self._ducked.pop(session_key, None)
                                ak = str(rec.get("app_key") or "")
                                if ak in prev_pending:
                                    self._pending_apps[ak] = prev_pending[ak]
                        if failed:
                            self._write_state_file_locked()
            except Exception:
                pass
            return len(self._ducked)

    def _match_live_session(
        self,
        entry: dict[str, object],
        indexed: list[tuple[int, str, str, str, str, object]],
        *,
        claimed_ids: set[int] | None = None,
    ):
        want_pid = int(entry.get("pid") or 0)
        want_key = str(entry.get("session_id") or "")
        want_ident = str(entry.get("identifier") or "")
        want_app_key = str(entry.get("app_key") or "")
        want_exe = str(entry.get("exe_name") or "").casefold()
        for pid, session_key, persist_id, _ak, _ex, sess in indexed:
            if claimed_ids is not None and id(sess) in claimed_ids:
                continue
            if pid == want_pid and session_key == want_key:
                if claimed_ids is not None:
                    claimed_ids.add(id(sess))
                return sess
        for pid, _session_key, persist_id, _ak, _ex, sess in indexed:
            if claimed_ids is not None and id(sess) in claimed_ids:
                continue
            if pid == want_pid and want_ident and persist_id == want_ident:
                if claimed_ids is not None:
                    claimed_ids.add(id(sess))
                return sess
        # Fallback when an app restarted its audio renderer with a new PID while ducked:
        # match by persistent app_key / exe_name ONLY if volume still matches ducked_volume.
        if want_app_key or want_exe:
            try:
                ducked_target = float(entry["ducked_volume"])
            except (KeyError, TypeError, ValueError):
                return None
            for _pid, _sk, _pi, ak, ex, sess in indexed:
                if claimed_ids is not None and id(sess) in claimed_ids:
                    continue
                same_app = bool(
                    (want_app_key and ak == want_app_key)
                    or (want_exe and ex == want_exe)
                )
                if not same_app:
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
                if abs(observed - ducked_target) <= self.EXTERNAL_CHANGE_TOLERANCE:
                    if claimed_ids is not None:
                        claimed_ids.add(id(sess))
                    return sess
        return None

    def restore(self, *, instant: bool = False) -> int:
        """Smoothly restore ducked sessions in 3-4 steps (~168 ms), skipping external volume edits."""
        with self._lock:
            if instant:
                self._cancel_hold_recheck_locked()
            self._load_pending_from_disk_locked()
            self._prune_pending_locked()
            if not instant and self._duck_requested.is_set():
                return 0
            if not self._ducked and not self._pending_apps:
                self._cancel_hold_recheck_locked()
                self._active = False
                self._clear_state_file_locked()
                return 0

            restored_count = 0
            preempted = False
            now_ts = round(time.time(), 3)
            missing_entries: list[dict[str, object]] = []
            resolved_pending_keys: set[str] = set()
            try:
                with self._com_scope():
                    excluded = self._excluded_pids()
                    sessions = self._get_sessions()
                    indexed = self._index_live_sessions(sessions, excluded)
                    claimed: set[int] = set()

                    # ramp item: [is_pending, key, vol, start_v, orig_v, last_v]
                    ramp: list[list[object]] = []
                    for key, entry in list(self._ducked.items()):
                        sess = self._match_live_session(entry, indexed, claimed_ids=claimed)
                        if sess is None:
                            missing_entries.append(dict(entry))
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
                        ramp.append([False, key, vol, observed, orig, observed])

                    for p_key, pend in list(self._pending_apps.items()):
                        p_orig = max(0.0, min(1.0, float(pend["original_volume"])))
                        p_duck = max(0.0, min(1.0, float(pend["ducked_volume"])))
                        saw_live_app = False
                        for _pid, _sk, _pi, ak, ex, sess in indexed:
                            if id(sess) in claimed:
                                continue
                            if not self._app_matches_pending(p_key, pend, ak, ex):
                                continue
                            saw_live_app = True
                            vol = getattr(sess, "SimpleAudioVolume", None)
                            if vol is None:
                                continue
                            try:
                                if bool(vol.GetMute()):
                                    continue
                                observed = float(vol.GetMasterVolume())
                            except Exception:
                                continue
                            if abs(observed - p_duck) <= self.EXTERNAL_CHANGE_TOLERANCE:
                                claimed.add(id(sess))
                                ramp.append([True, p_key, vol, observed, p_orig, observed])
                        if saw_live_app:
                            resolved_pending_keys.add(p_key)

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
                                _is_pend, _r_key, vol, start_v, orig_v, last_v = item
                                if vol is None:
                                    continue
                                try:
                                    if step_idx > 1:
                                        if bool(vol.GetMute()):
                                            item[2] = None
                                            continue
                                        cur_obs = float(vol.GetMasterVolume())
                                        if abs(cur_obs - float(last_v)) > self.EXTERNAL_CHANGE_TOLERANCE:
                                            item[2] = None
                                            continue
                                    new_v = (
                                        float(orig_v)
                                        if step_idx == steps
                                        else round(float(start_v) + (float(orig_v) - float(start_v)) * frac, 4)
                                    )
                                    vol.SetMasterVolume(float(new_v), None)
                                    item[5] = new_v
                                    if step_idx == steps:
                                        restored_count += 1
                                except Exception:
                                    item[2] = None
                        if preempted:
                            for item in ramp:
                                is_pend = bool(item[0])
                                r_key = str(item[1])
                                last_v = round(float(item[5]), 4)
                                if is_pend:
                                    if r_key in self._pending_apps:
                                        self._pending_apps[r_key]["ducked_volume"] = last_v
                                elif r_key in self._ducked:
                                    self._ducked[r_key]["ducked_volume"] = last_v
            except Exception:
                pass

            if preempted:
                self._write_state_file_locked()
            else:
                self._cancel_hold_recheck_locked()
                self._ducked.clear()
                self._active = False
                for p_key in resolved_pending_keys:
                    self._pending_apps.pop(p_key, None)
                for miss in missing_entries:
                    app_key = str(miss.get("app_key") or miss.get("identifier") or "")
                    if app_key:
                        self._remember_pending_locked(
                            app_key,
                            orig=float(miss["original_volume"]),
                            ducked=float(miss["ducked_volume"]),
                            ts=now_ts,
                            exe_name=str(miss.get("exe_name") or ""),
                        )
                self._write_state_file_locked()
            return restored_count

    def restore_before_app_close(self, *, pid: int | None = None, exe_name: str = "") -> int:
        """Instantly restore ducked sessions of an app about to receive WM_CLOSE so Windows saves 100%."""
        want_pid: int | None = None
        if pid is not None:
            try:
                p_int = int(pid)
                if p_int > 0:
                    want_pid = p_int
            except (TypeError, ValueError):
                want_pid = None
        raw_exe = str(exe_name or "").strip()
        want_full = _normalize_exe_path(raw_exe) if ("\\" in raw_exe or "/" in raw_exe) else ""
        want_base = _normalize_exe_name(raw_exe)
        if want_pid is None and not want_base:
            return 0

        def _entry_matches(entry_pid: int | None, entry_app_key: str, entry_exe: str) -> bool:
            if want_pid is not None and entry_pid is not None and entry_pid == want_pid:
                return True
            ak_low = str(entry_app_key or "").casefold()
            ex_low = str(entry_exe or "").casefold()
            if want_full and ak_low == want_full:
                return True
            if want_base:
                if ex_low == want_base:
                    return True
                if ak_low.endswith(".exe") and _normalize_exe_name(ak_low) == want_base:
                    return True
            return False

        with self._lock:
            self._load_pending_from_disk_locked()
            self._prune_pending_locked()
            if not self._ducked and not self._pending_apps:
                return 0

            matched_ducked_keys = [
                k
                for k, e in self._ducked.items()
                if _entry_matches(
                    int(e.get("pid") or 0) or None,
                    str(e.get("app_key") or ""),
                    str(e.get("exe_name") or ""),
                )
            ]
            matched_pending_keys = [
                k
                for k, p in self._pending_apps.items()
                if _entry_matches(None, k, str(p.get("exe_name") or ""))
            ]
            if not matched_ducked_keys and not matched_pending_keys:
                return 0

            restored = 0
            try:
                with self._com_scope():
                    excluded = self._excluded_pids()
                    sessions = self._get_sessions()
                    indexed = self._index_live_sessions(sessions, excluded)
                    claimed: set[int] = set()

                    for key in matched_ducked_keys:
                        entry = self._ducked.get(key)
                        if entry is None:
                            continue
                        sess = self._match_live_session(entry, indexed, claimed_ids=claimed)
                        if sess is not None:
                            vol = getattr(sess, "SimpleAudioVolume", None)
                            if vol is not None:
                                try:
                                    if not bool(vol.GetMute()):
                                        observed = float(vol.GetMasterVolume())
                                        ducked_target = float(entry["ducked_volume"])
                                        if abs(observed - ducked_target) <= self.EXTERNAL_CHANGE_TOLERANCE:
                                            orig = max(0.0, min(1.0, float(entry["original_volume"])))
                                            vol.SetMasterVolume(orig, None)
                                            restored += 1
                                except Exception:
                                    pass
                        self._ducked.pop(key, None)

                    for p_key in matched_pending_keys:
                        pend = self._pending_apps.get(p_key)
                        if pend is None:
                            continue
                        p_orig = max(0.0, min(1.0, float(pend["original_volume"])))
                        p_duck = max(0.0, min(1.0, float(pend["ducked_volume"])))
                        for _pid, _sk, _pi, ak, ex, sess in indexed:
                            if id(sess) in claimed:
                                continue
                            if not self._app_matches_pending(p_key, pend, ak, ex):
                                continue
                            vol = getattr(sess, "SimpleAudioVolume", None)
                            if vol is None:
                                continue
                            try:
                                if bool(vol.GetMute()):
                                    continue
                                observed = float(vol.GetMasterVolume())
                                if abs(observed - p_duck) <= self.EXTERNAL_CHANGE_TOLERANCE:
                                    claimed.add(id(sess))
                                    vol.SetMasterVolume(p_orig, None)
                                    restored += 1
                            except Exception:
                                continue
                        self._pending_apps.pop(p_key, None)
            except Exception:
                pass

            if not self._ducked:
                self._active = False
            self._write_state_file_locked()
            return restored

    def restore_async(self) -> None:
        """Run smooth restore on a background daemon thread without blocking the Qt UI loop."""
        hold_active = self._is_hold_active()
        with self._lock:
            if not self._ducked and not self._active:
                self._cancel_hold_recheck_locked()
                self._write_state_file_locked()
                return
            if hold_active:
                self._cancel_hold_recheck_locked()
                gen = self._duck_gen
                timer = threading.Timer(self._hold_recheck_s, self._on_hold_recheck, args=(gen,))
                timer.name = "skynet-audio-unduck-recheck"
                timer.daemon = True
                self._hold_recheck_timer = timer
                timer.start()
                return
            self._cancel_hold_recheck_locked()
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

    def _on_hold_recheck(self, scheduled_gen: int) -> None:
        with self._lock:
            self._hold_recheck_timer = None
            if self._duck_gen != scheduled_gen or self._duck_requested.is_set():
                return
            if not self._ducked and not self._active:
                return
        if self._is_hold_active():
            with self._lock:
                if (
                    self._duck_gen == scheduled_gen
                    and not self._duck_requested.is_set()
                    and (self._ducked or self._active)
                    and self._hold_recheck_timer is None
                ):
                    timer = threading.Timer(
                        self._hold_recheck_s,
                        self._on_hold_recheck,
                        args=(scheduled_gen,),
                    )
                    timer.name = "skynet-audio-unduck-recheck"
                    timer.daemon = True
                    self._hold_recheck_timer = timer
                    timer.start()
            return
        with self._lock:
            if self._duck_gen != scheduled_gen or self._duck_requested.is_set():
                return
            if not self._ducked and not self._active:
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
        """Recover foreign sessions left ducked by an abnormal previous termination or PID swap."""
        with self._lock:
            self._cancel_hold_recheck_locked()
            self._pending_loaded = True
            if self._state_path is None or not self._state_path.is_file():
                return 0
            try:
                doc = json.loads(self._state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                self._clear_state_file_locked()
                return 0
            if not isinstance(doc, dict):
                self._clear_state_file_locked()
                return 0

            now = time.time()
            saved_list = doc.get("sessions")
            saved_pending = doc.get("pending_apps")
            if isinstance(saved_pending, dict):
                for raw_key, raw_entry in saved_pending.items():
                    key = str(raw_key or "").strip()
                    if not key:
                        continue
                    cleaned = self._sanitize_pending_entry(raw_entry, now)
                    if cleaned is not None:
                        self._pending_apps[key] = cleaned
            self._prune_pending_locked(now)

            has_sessions = isinstance(saved_list, list) and bool(saved_list)
            if not has_sessions and not self._pending_apps:
                self._clear_state_file_locked()
                return 0

            recovered = 0
            try:
                with self._com_scope():
                    excluded = self._excluded_pids()
                    sessions = self._get_sessions()
                    indexed = self._index_live_sessions(sessions, excluded)
                    claimed: set[int] = set()

                    if has_sessions:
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
                            sess = self._match_live_session(entry, indexed, claimed_ids=claimed)
                            if sess is None:
                                app_key = str(entry.get("app_key") or entry.get("identifier") or "")
                                entry_ts = entry.get("ts", now)
                                try:
                                    ts_val = float(entry_ts)
                                except (TypeError, ValueError):
                                    ts_val = now
                                if app_key and (now - ts_val) <= self.PENDING_APP_TTL_S:
                                    self._remember_pending_locked(
                                        app_key,
                                        orig=orig,
                                        ducked=ducked_target,
                                        ts=ts_val,
                                        exe_name=str(entry.get("exe_name") or ""),
                                    )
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

                    for p_key, pend in list(self._pending_apps.items()):
                        p_orig = max(0.0, min(1.0, float(pend["original_volume"])))
                        p_duck = max(0.0, min(1.0, float(pend["ducked_volume"])))
                        saw_live = False
                        for _pid, _sk, _pi, ak, ex, sess in indexed:
                            if id(sess) in claimed:
                                continue
                            if not self._app_matches_pending(p_key, pend, ak, ex):
                                continue
                            saw_live = True
                            vol = getattr(sess, "SimpleAudioVolume", None)
                            if vol is None:
                                continue
                            try:
                                if bool(vol.GetMute()):
                                    continue
                                observed = float(vol.GetMasterVolume())
                                if abs(observed - p_duck) <= self.EXTERNAL_CHANGE_TOLERANCE:
                                    claimed.add(id(sess))
                                    vol.SetMasterVolume(p_orig, None)
                                    recovered += 1
                            except Exception:
                                continue
                        if saw_live:
                            self._pending_apps.pop(p_key, None)
            except Exception:
                pass
            self._write_state_file_locked()
            return recovered
