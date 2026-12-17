"""Windows global hotkey manager (Ctrl+Shift+Space) for SkynetVS Modern UI.

Uses Win32 RegisterHotKey / UnregisterHotKey and QAbstractNativeEventFilter so
Push-to-Talk can be triggered even when SkynetVS is minimized to the tray or
running behind other windows.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer
from PySide6.QtWidgets import QApplication

WM_HOTKEY = 0x0312
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
HOTKEY_ID = 0x534B


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Registers and dispatches Win32 Ctrl+Shift+Space without stealing focus."""

    def __init__(self, callback: Callable[[], None], *, user32=None):
        super().__init__()
        self._callback = callback
        self._user32 = user32
        self._registered = False
        self._installed_app: QApplication | None = None
        self.last_error: str = ""

    @property
    def is_registered(self) -> bool:
        return self._registered

    def _resolve_user32(self):
        if self._user32 is not None:
            return self._user32
        windll = getattr(ctypes, "windll", None)
        return getattr(windll, "user32", None) if windll is not None else None

    def register(self, app: QApplication | None = None) -> bool:
        """Register Ctrl+Shift+Space globally and attach the Qt native event filter."""
        if os.name != "nt":
            self.last_error = ""
            return False

        target_app = app if app is not None else QApplication.instance()
        if self._registered:
            if target_app is not None and self._installed_app is not target_app:
                if self._installed_app is not None:
                    try:
                        self._installed_app.removeNativeEventFilter(self)
                    except Exception:
                        pass
                target_app.installNativeEventFilter(self)
                self._installed_app = target_app
            return True

        u32 = self._resolve_user32()
        if u32 is None:
            self.last_error = "Win32 user32 недоступен для регистрации горячей клавиши."
            return False

        try:
            ok = u32.RegisterHotKey(
                None,
                HOTKEY_ID,
                MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT,
                VK_SPACE,
            )
        except Exception:
            self.last_error = "Комбинация Ctrl+Shift+Space занята другой программой."
            self._registered = False
            return False

        if not ok:
            self.last_error = "Комбинация Ctrl+Shift+Space занята другой программой."
            self._registered = False
            return False

        self._registered = True
        self.last_error = ""
        if target_app is not None:
            target_app.installNativeEventFilter(self)
            self._installed_app = target_app
        return True

    def unregister(self, app: QApplication | None = None) -> bool:
        """Remove native event filter and unregister the Win32 hotkey idempotently."""
        target_app = app if app is not None else self._installed_app
        if target_app is None:
            target_app = QApplication.instance()
        if target_app is not None:
            try:
                target_app.removeNativeEventFilter(self)
            except Exception:
                pass
        self._installed_app = None

        if not self._registered:
            return False
        self._registered = False

        if os.name != "nt":
            return False

        u32 = self._resolve_user32()
        if u32 is None:
            return False
        try:
            return bool(u32.UnregisterHotKey(None, HOTKEY_ID))
        except Exception:
            return False

    def nativeEventFilter(self, eventType, message):
        raw_type = bytes(eventType) if not isinstance(eventType, bytes) else eventType
        if raw_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                addr = int(message)
                if addr:
                    msg = ctypes.cast(addr, ctypes.POINTER(wintypes.MSG)).contents
                    if int(msg.message) == WM_HOTKEY and int(msg.wParam) == HOTKEY_ID:
                        QTimer.singleShot(0, self._callback)
                        return True, 0
            except (TypeError, ValueError, OSError):
                return False, 0
        return False, 0
