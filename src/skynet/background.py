"""Read-only preparation and single-use execution for the Windows port."""
from contextlib import contextmanager
import inspect
import threading
import time

from . import applications
from .music import MediaAction


def _make_media_action(cls,skill,target="strict",*,allow_launch=False):
    try:
        sig = inspect.signature(cls)
        has_kw = any(p.kind==inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        accepts_target = "target" in sig.parameters or has_kw
        accepts_launch = "allow_launch" in sig.parameters or has_kw
    except (TypeError,ValueError):
        accepts_target = accepts_launch = True
    kwargs = {}
    if accepts_target:
        kwargs["target"] = target
    if accepts_launch and allow_launch:
        kwargs["allow_launch"] = True
    return cls(skill,**kwargs)


@contextmanager
def apartment():
    from winrt.runtime import ApartmentType,init_apartment,uninit_apartment
    init_apartment(ApartmentType.MULTI_THREADED)
    try:
        yield
    finally:
        uninit_apartment()


class Lookup:
    """Read-only preparation. No broker, approval, profile or UI in the worker."""
    preparing = True
    capture = None
    audio = None
    guarded = True
    transfer = None

    def __init__(self,skill,*,code=None,pin=None,generation=None,inspect=None,media_target="strict",
                 ergonomic=False,on_done=None):
        self.inspect = inspect
        self.closing = skill=="CLOSE_APP"
        self.observing = skill=="ACTIVE_WINDOW_INFO"
        self.launch = code is not None and not self.closing
        self.window = self.launch or self.closing or self.observing
        self.media = not self.window
        self.media_target = media_target
        self.ergonomic = bool(ergonomic)
        self.on_done = on_done
        self.code,self.pin,self.generation = code,pin,generation
        self.skill = skill
        self.done = threading.Event()
        self.cancelled = threading.Event()
        self.deadline = time.monotonic()+7
        self.result = None
        self.error = "device_unavailable"
        self.initialized = False

    def start(self):
        threading.Thread(target=self.run,daemon=True).start()

    def run(self):
        try:
            with apartment():
                self.initialized = True
                if not self.cancelled.is_set():
                    if self.inspect:
                        self.result = self.inspect()
                    elif self.launch:
                        self.result = (applications.Launch(self.code,self.pin,ergonomic=True)
                                       if self.ergonomic else applications.Launch(self.code,self.pin))
                    else:
                        allow_launch = bool(
                            self.ergonomic and self.skill=="MUSIC_PLAY" and self.media_target=="yandex_music"
                        )
                        self.result = _make_media_action(
                            MediaAction,self.skill,self.media_target,allow_launch=allow_launch
                        )
        except ValueError as exc:
            self.error = str(exc)
        except Exception:
            self.result = None
        finally:
            self.done.set()
            self._notify_done()

    def _notify_done(self):
        cb = self.on_done
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def stop(self):
        self.cancelled.set()
        return True


class BackgroundAction:
    """One approved operation. Only the host thread can finish its durable receipt."""
    def __init__(self,op,plan,binding,*,on_done=None,timeout_s=15):
        self.op,self.plan,self.binding = op,plan,binding
        self.on_done = on_done
        self.gate = threading.Lock()
        self.media = plan.media
        self.launch = plan.launch
        self.closing = plan.closing is not None
        self.window = bool(self.launch or self.closing)
        self.audio = plan.audio
        self.finalization = plan.finalization
        self.capture = plan.capture
        if self.capture:
            self.ready = threading.Event()
            self.decision = threading.Event()
            self.accepted = False
        self.guarded = bool(self.window or self.media or self.audio or self.finalization or self.capture)
        self.retain = True
        self.claimed = False
        self.transfer = plan.transfer
        self.cancelled = self.transfer.cancelled if self.transfer else threading.Event()
        self.done = threading.Event()
        self.result = None
        self.deadline = time.monotonic()+timeout_s

    def stop(self):
        if self.transfer:
            return self.transfer.stop()
        with self.gate:
            if self.capture:
                if self.accepted:
                    return False
                self.cancelled.set()
                self.decision.set()
                return True
            if self.guarded:
                self.retain = False
                if self.claimed or self.done.is_set():
                    return False
                self.cancelled.set()
                return True
            self.cancelled.set()
            if self.done.is_set():
                self.plan.reply.clear()

    def claim(self,wall,authorized,expires,deadline,valid):
        # Serialize cancellation against reservation of the only external call.
        # Never hold this lock during a system call.
        with self.gate:
            if (self.cancelled.is_set() or self.claimed or not valid() or not authorized<=wall()<expires
                    or time.monotonic_ns()>=deadline or time.monotonic()>=self.deadline):
                return False
            self.claimed = True
            return True

    def _notify_done(self):
        cb = self.on_done
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def release_capture(self):
        # Until the owner adopts the process, only this worker may drain it.
        if self.result and self.result.status.value=="SUCCEEDED":
            self.ready.set()
            self._notify_done()
            self.decision.wait(max(0,self.deadline-time.monotonic()))
        with self.gate:
            if self.accepted:
                return
            self.cancelled.set()
        try:
            self.capture.stop()
        except Exception:
            # No failed start is ever eligible for a library receipt.
            self.result = None

    def run(self,broker,request,grant,authority):
        try:
            if self.media or self.launch:
                try:
                    with apartment():
                        self.result = broker.execute(request,grant)
                except Exception:
                    self.result = None
            else:
                self.result = broker.execute(request,grant)
        finally:
            authority.close()
            if self.capture:
                self.release_capture()
            with self.gate:
                if self.plan.reply is not None and self.cancelled.is_set():
                    self.plan.reply.clear()
                self.done.set()
            self._notify_done()
