"""Expanded SkynetVS Desktop UI 3.0 window — «Сцена Ядра / Core Stage».

Design & honesty rules:
- Two-mode layout without a permanent left sidebar:
  - Mode A ("commands" / Core Stage): full-width radial-aura stage with the SINGLE shared 3D Orb
    mounted centrally at 270x270 (or 168x168 on short <=600px screens, both hero/large.frag),
    live timer pill below, airy single-reply Spotlight dialogue focus (only feed_cards[0] visible),
    active attention zone, floating bottom glass input capsule (with embedded spoken_mode toggle),
    and slide-out right StageDrawer ("История и таймер").
  - Mode B (secondary sections: reminders, chat, learning, capture, settings, diagnostics):
    clean horizontal navigation bar ("← На сцену Ядра" + section tabs) with the SAME single
    Orb docked compactly in header_orb_slot (44x44).
- Zero color Windows emoji in visible Core Stage / StageDrawer controls: monochrome QPainter icons.
- Strictly ONE shared Orb instance across CompactCompanion, Core Stage, and secondary header.
- Hidden compatibility mirrors (last_result_view, journal_view, btn_mode, btn_classic_ui)
  preserve all Desktop 0.9.x verification contracts.
"""
from __future__ import annotations

import ctypes
from math import cos, pi, radians, sin, sqrt
import sys
import time

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QVariantAnimation,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from skynet import lab_release
from skynet.indication import Core, Mic
from .card_events import bind_card
from .compact import MicLevelMeter
from .icons import make_icon, make_pixmap
from .state import (
    CORE_LABELS,
    MIC_LABELS,
    UIState,
    format_decision_target_text,
    format_placeholder,
    format_voice_warning,
    humanize_seconds_text,
)
from .theme import (
    DESKTOP_QSS,
    apply_pointing_hand_cursors,
    install_ru_context_menu_tree,
    style_dark_menu,
)

_QUICK_ACTION_ICONS: dict[str, str] = {
    "ack_due": "check",
    "edit_reminder_time": "edit",
    "cancel_reminder": "close",
    "restore_reminder": "undo",
    "undo_audio": "undo",
}


def _format_timer_span(seconds: int) -> str:
    rem = max(0, int(seconds))
    mm, ss = divmod(rem, 60)
    hh, mm = divmod(mm, 60)
    return f"{hh:02d}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}"


def _format_ai_mem_compact(mb: float) -> str:
    val = max(0.0, float(mb or 0.0))
    if val >= 1024.0:
        return f"ИИ {val / 1024.0:.1f} ГБ"
    return f"ИИ {val:.0f} МБ"


def _format_ttfa_human(ms: float) -> str:
    val = max(0.0, float(ms))
    if val < 1000.0:
        return f"{val:.0f} мс"
    return f"{val / 1000.0:.1f}".replace(".", ",") + " с"


def ensure_win32_resizable_maximize_style(hwnd: int) -> int:
    """Ensure Win32 `GWL_STYLE` includes `WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_THICKFRAME` and active `SC_CLOSE`."""
    if sys.platform != "win32" or int(hwnd or 0) <= 0:
        return 0
    try:
        from ctypes import wintypes

        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.IsWindow.argtypes = (wintypes.HWND,)
        u32.IsWindow.restype = wintypes.BOOL
        u32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        u32.GetWindowLongW.restype = ctypes.c_long
        u32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
        u32.SetWindowLongW.restype = ctypes.c_long
        u32.SetWindowPos.argtypes = (
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        )
        u32.SetWindowPos.restype = wintypes.BOOL
        u32.GetSystemMenu.argtypes = (wintypes.HWND, wintypes.BOOL)
        u32.GetSystemMenu.restype = wintypes.HMENU
        u32.EnableMenuItem.argtypes = (wintypes.HMENU, wintypes.UINT, wintypes.UINT)
        u32.EnableMenuItem.restype = wintypes.BOOL
        u32.DrawMenuBar.argtypes = (wintypes.HWND,)
        u32.DrawMenuBar.restype = wintypes.BOOL

        h_wnd = wintypes.HWND(int(hwnd))
        if not u32.IsWindow(h_wnd):
            return 0
        GWL_STYLE = -16
        want_bits = 0x00010000 | 0x00020000 | 0x00040000  # WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_THICKFRAME
        cur_u = int(u32.GetWindowLongW(h_wnd, GWL_STYLE)) & 0xFFFFFFFF
        if cur_u and (cur_u & want_bits) != want_bits:
            new_u = (cur_u | want_bits) & 0xFFFFFFFF
            new_signed = new_u - 0x100000000 if (new_u & 0x80000000) else new_u
            u32.SetWindowLongW(h_wnd, GWL_STYLE, ctypes.c_long(new_signed))
            # SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED = 0x0037
            u32.SetWindowPos(h_wnd, None, 0, 0, 0, 0, 0x0037)
        h_menu = u32.GetSystemMenu(h_wnd, False)
        if h_menu:
            # SC_CLOSE (0xF060), MF_BYCOMMAND | MF_ENABLED (0x00000000)
            u32.EnableMenuItem(h_menu, 0xF060, 0x00000000)
            u32.DrawMenuBar(h_wnd)
        return int(u32.GetWindowLongW(h_wnd, GWL_STYLE)) & 0xFFFFFFFF
    except Exception:
        return 0


def apply_win11_dwm_frame(widget: QWidget, *, smoke: bool = False) -> bool:
    """Apply seamless Windows 11 dark DWM titlebar/frame attributes safely (no-op on offscreen/smoke)."""
    if smoke or sys.platform != "win32":
        return False
    app = QApplication.instance()
    if app is None or app.platformName().lower() != "windows":
        return False
    try:
        hwnd = int(widget.winId())
    except Exception:
        return False
    if hwnd <= 0:
        return False
    if widget.parentWidget() is None and not (widget.windowFlags() & Qt.FramelessWindowHint):
        ensure_win32_resizable_maximize_style(hwnd)
    try:
        dwmapi = ctypes.windll.dwmapi
        fn = dwmapi.DwmSetWindowAttribute
        fn.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
        fn.restype = ctypes.c_long
    except Exception:
        return False
    applied_any = False
    for attr_id, c_val in (
        (20, ctypes.c_int(1)),              # DWMWA_USE_IMMERSIVE_DARK_MODE
        (35, ctypes.c_uint32(0x001E130B)),  # DWMWA_CAPTION_COLOR (#0b131e -> COLORREF)
        (36, ctypes.c_uint32(0x00F2F4EA)),  # DWMWA_TEXT_COLOR (#eaf4f2 -> COLORREF)
        (33, ctypes.c_int(2)),              # DWMWA_WINDOW_CORNER_PREFERENCE = DWMWCP_ROUND
    ):
        try:
            hr = int(fn(ctypes.c_void_p(hwnd), ctypes.c_uint32(attr_id), ctypes.byref(c_val), ctypes.sizeof(c_val)))
            if hr == 0:
                applied_any = True
        except Exception:
            continue
    return applied_any


class _DrawerScrim(QWidget):
    """Translucent veil and multi-layer soft halo shadow underneath the floating StageDrawer."""

    EXTRA_VEIL_W = 110
    CORNER_RADIUS = 20.0

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self._drawer_rect = QRectF()
        self._opacity = 1.0
        self.hide()

    def set_drawer_rect(self, rect: QRectF, *, opacity: float = 1.0) -> None:
        self._drawer_rect = QRectF(rect)
        self._opacity = max(0.0, min(1.0, float(opacity)))
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        w, h = float(self.width()), float(self.height())
        if w <= 0.0 or h <= 0.0 or self._opacity <= 0.01:
            return
        op = self._opacity
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            # Soft horizontal dark veil gently receding HUD cards underneath
            veil = QLinearGradient(0.0, 0.0, w, 0.0)
            veil.setColorAt(0.0, QColor(3, 8, 14, 0))
            veil.setColorAt(0.28, QColor(3, 8, 14, int(round(36 * op))))
            veil.setColorAt(0.62, QColor(3, 8, 14, int(round(92 * op))))
            veil.setColorAt(1.0, QColor(3, 8, 14, int(round(138 * op))))
            p.fillRect(self.rect(), veil)

            # Multi-layer rounded ambient drop shadow behind the floating 20 px drawer
            dr = self._drawer_rect
            if dr.width() > 20.0 and dr.height() > 20.0:
                p.setPen(Qt.NoPen)
                for spread, dy, alpha in (
                    (18.0, 4.0, 11),
                    (13.0, 3.0, 18),
                    (9.0, 2.0, 28),
                    (5.0, 1.5, 40),
                    (2.0, 1.0, 52),
                ):
                    sh_rect = dr.adjusted(-spread, -spread + dy, spread, spread + dy)
                    rad = self.CORNER_RADIUS + spread * 0.65
                    p.setBrush(QColor(1, 5, 10, int(round(alpha * op))))
                    p.drawRoundedRect(sh_rect, rad, rad)


_DrawerShadowStrip = _DrawerScrim


class _SectionTileButton(QPushButton):
    """Interactive glass tile card inside SectionsPopover (18x18 icon + bold title + 1-line subtitle)."""

    def __init__(self, key: str, icon_kind: str, title: str, subtitle: str, *, active: bool = False, parent=None):
        super().__init__("", parent)
        self.section_key = str(key)
        self.icon_kind = str(icon_kind)
        self.title_text = str(title)
        self.subtitle_text = str(subtitle)
        self.setObjectName("SectionTileBtn")
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        self.setMinimumSize(228, 66)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 9, 10, 9)
        lay.setSpacing(10)

        self._icon_box = QFrame(self)
        self._icon_box.setObjectName("SectionTileIconBox")
        self._icon_box.setFixedSize(36, 36)
        self._icon_box.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        ibl = QVBoxLayout(self._icon_box)
        ibl.setContentsMargins(0, 0, 0, 0)
        ibl.setAlignment(Qt.AlignCenter)
        self._icon_lbl = QLabel(self._icon_box)
        self._icon_lbl.setFixedSize(18, 18)
        self._icon_lbl.setAlignment(Qt.AlignCenter)
        self._icon_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._icon_lbl.setStyleSheet("border: none; background: transparent;")
        ibl.addWidget(self._icon_lbl)
        lay.addWidget(self._icon_box, 0, Qt.AlignVCenter)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(2)
        self._title_lbl = QLabel(title, self)
        self._title_lbl.setTextFormat(Qt.PlainText)
        self._title_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._sub_lbl = QLabel(subtitle, self)
        self._sub_lbl.setTextFormat(Qt.PlainText)
        self._sub_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        txt_col.addWidget(self._title_lbl)
        txt_col.addWidget(self._sub_lbl)
        lay.addLayout(txt_col, 1)

        self.set_active(active)

    def set_active(self, active: bool) -> None:
        flag = bool(active)
        self.setProperty("active", flag)
        self._icon_box.setProperty("active", flag)
        self._icon_lbl.setPixmap(make_pixmap(self.icon_kind, 18, "#9ef9ea" if flag else "#7be6d6"))
        self._title_lbl.setStyleSheet(
            f"color: {'#a8fff0' if flag else '#eff8f6'}; font-size: 12.5px; font-weight: 600; "
            "border: none; background: transparent;"
        )
        self._sub_lbl.setStyleSheet(
            f"color: {'#b5ded8' if flag else '#84a7a2'}; font-size: 10.5px; "
            "border: none; background: transparent;"
        )
        self.style().unpolish(self)
        self.style().polish(self)
        self._icon_box.style().unpolish(self._icon_box)
        self._icon_box.style().polish(self._icon_box)


class _CurrentPageStackedWidget(QStackedWidget):
    """QStackedWidget whose sizeHint/minimumSizeHint tracks only the currently active page."""

    def sizeHint(self) -> QSize:
        cur = self.currentWidget()
        if cur is not None:
            return cur.sizeHint()
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        cur = self.currentWidget()
        if cur is not None:
            return cur.minimumSizeHint()
        return super().minimumSizeHint()

    def setCurrentIndex(self, index: int) -> None:
        super().setCurrentIndex(index)
        self.updateGeometry()

    def setCurrentWidget(self, widget: QWidget) -> None:
        super().setCurrentWidget(widget)
        self.updateGeometry()


class SectionsPopover(QWidget):
    """Floating rounded frosted-glass 2x3 section launcher opened by the header ⊞ button (zero settings duplicate)."""

    section_selected = Signal(str)
    closed = Signal()
    CORNER_RADIUS = 18.0

    ITEMS: tuple[tuple[str, str, str, str], ...] = (
        ("reminders", "timer", "Напоминания", "Таймеры и расписание"),
        ("chat", "chat", "Диалог с Ядром", "Вопросы и доказательства"),
        ("learning", "spark", "Обучение", "Память и личные фразы"),
        ("capture", "video", "Окна и запись", "Экран, звук и снимки"),
        ("tunnels", "globe", "Туннели", "Удалённый доступ HTTPS"),
        ("diagnostics", "activity", "Диагностика", "Журналы и обновления"),
    )

    def __init__(self, parent=None, *, current_page: str = "commands"):
        super().__init__(parent)
        self.setObjectName("SectionsPopover")
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet(DESKTOP_QSS)
        self.tiles: dict[str, _SectionTileButton] = {}
        self.last_hide_mono: float = 0.0
        self._last_external_hide_mono: float = 0.0
        self._closed_by_choice: bool = False
        self.anchor_global_rect: QRect | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 14)
        root.setSpacing(10)

        cap = QLabel("РАБОЧИЕ РАЗДЕЛЫ", self)
        cap.setObjectName("SectionCap")
        root.addWidget(cap)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        for idx, (key, icon_kind, title, subtitle) in enumerate(self.ITEMS):
            tile = _SectionTileButton(
                key,
                icon_kind,
                title,
                subtitle,
                active=(current_page == key),
                parent=self,
            )
            tile.clicked.connect(lambda _c=False, k=key: self._choose(k))
            grid.addWidget(tile, idx // 2, idx % 2)
            self.tiles[key] = tile
        root.addLayout(grid)

    def set_current_page(self, current_page: str) -> None:
        for key, tile in self.tiles.items():
            tile.set_active(key == current_page)

    def set_anchor_global_rect(self, rect: QRect | None) -> None:
        self.anchor_global_rect = QRect(rect) if rect is not None else None

    def _choose(self, key: str) -> None:
        self._closed_by_choice = True
        try:
            self.hide()
        finally:
            self._closed_by_choice = False
        self.section_selected.emit(key)

    def showEvent(self, event) -> None:
        self._closed_by_choice = False
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        now = time.monotonic()
        self.last_hide_mono = now
        self._last_external_hide_mono = 0.0 if self._closed_by_choice else now
        self.closed.emit()

    def paintEvent(self, event) -> None:
        w, h = float(self.width()), float(self.height())
        if w <= 1.0 or h <= 1.0:
            return
        r = self.CORNER_RADIUS
        rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, r, r)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            grad = QLinearGradient(0.0, rect.top(), 0.0, rect.bottom())
            grad.setColorAt(0.0, QColor(14, 26, 40, 248))
            grad.setColorAt(0.55, QColor(11, 20, 32, 250))
            grad.setColorAt(1.0, QColor(9, 17, 27, 252))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawPath(clip_path)

            p.save()
            p.setClipPath(clip_path)
            sheen = QLinearGradient(0.0, rect.top(), 0.0, rect.top() + 44.0)
            sheen.setColorAt(0.0, QColor(255, 255, 255, 18))
            sheen.setColorAt(0.5, QColor(156, 240, 226, 7))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), 44.0), sheen)
            p.restore()

            p.setPen(QPen(QColor(102, 232, 212, 86), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(clip_path)


def _segment_intersects_rect(p1: QPointF, p2: QPointF, rect: QRectF) -> bool:
    """Exact Liang-Barsky 2D segment-vs-AABB intersection test for neural readability mask."""
    x0, y0 = p1.x(), p1.y()
    dx, dy = p2.x() - x0, p2.y() - y0
    t0, t1 = 0.0, 1.0
    for p_val, q_val in (
        (-dx, x0 - rect.left()),
        (dx, rect.right() - x0),
        (-dy, y0 - rect.top()),
        (dy, rect.bottom() - y0),
    ):
        if abs(p_val) < 1e-9:
            if q_val < 0.0:
                return False
        else:
            r = q_val / p_val
            if p_val < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


# Precomputed Terminator Salvation Mainframe neural backdrop graph (Stage A.1):
# - tier == 0 (8 roots: 0..3 left, 13..16 right): circular arc anchors at r_anchor = slot_w * 0.445
#   left hemisphere angles ~128..232 deg, right hemisphere angles -52..+52 deg.
#   Tuple format: (side, param_a, param_b, is_hub, hub_r, tier)
#     * tier == 0: param_a = angle_deg, param_b = 0.0 (radial circular anchor around (cx, cy))
#     * tier >= 1: param_a = u_out (0..1 outward from orb halo to window edge), param_b = ny (0..1 height)
# - 4 asymmetric rotating 7-vertex geodesic mini-hubs: radii 16.0, 13.0, 14.0, 10.5 px.
_SALVATION_NEURAL_NODES: tuple[tuple[int, float, float, bool, float, int], ...] = (
    # Left hemisphere (0..12)
    (-1, 229.0, 0.0, False, 0.0, 0),   # 0: upper-left circular root (exits cleanly via corner)
    (-1, 198.0, 0.0, False, 0.0, 0),   # 1: mid-upper-left circular root
    (-1, 162.0, 0.0, False, 0.0, 0),   # 2: mid-lower-left circular root
    (-1, 131.0, 0.0, False, 0.0, 0),   # 3: lower-left circular root (exits cleanly via corner)
    (-1, 0.31, 0.12, False, 0.0, 1),   # 4
    (-1, 0.44, 0.27, False, 0.0, 1),   # 5
    (-1, 0.37, 0.47, False, 0.0, 1),   # 6
    (-1, 0.48, 0.64, False, 0.0, 1),   # 7
    (-1, 0.31, 0.82, False, 0.0, 1),   # 8
    (-1, 0.83, 0.17, True, 16.0, 2),   # 9: Hub 1 (upper-left, r=16.0 px)
    (-1, 0.91, 0.45, False, 0.0, 2),   # 10
    (-1, 0.79, 0.78, True, 13.0, 2),   # 11: Hub 2 (lower-left, r=13.0 px)
    (-1, 0.57, 0.91, False, 0.0, 2),   # 12
    # Right hemisphere (13..25)
    (1, -49.0, 0.0, False, 0.0, 0),    # 13: upper-right circular root (exits cleanly via corner)
    (1, -18.0, 0.0, False, 0.0, 0),    # 14: mid-upper-right circular root
    (1, 18.0, 0.0, False, 0.0, 0),     # 15: mid-lower-right circular root
    (1, 49.0, 0.0, False, 0.0, 0),     # 16: lower-right circular root (exits cleanly via corner)
    (1, 0.35, 0.15, False, 0.0, 1),    # 17
    (1, 0.46, 0.31, False, 0.0, 1),    # 18
    (1, 0.34, 0.49, False, 0.0, 1),    # 19
    (1, 0.45, 0.66, False, 0.0, 1),    # 20
    (1, 0.33, 0.84, False, 0.0, 1),    # 21
    (1, 0.85, 0.23, True, 14.0, 2),    # 22: Hub 3 (upper-right, r=14.0 px)
    (1, 0.93, 0.49, False, 0.0, 2),    # 23
    (1, 0.74, 0.71, True, 10.5, 2),    # 24: Hub 4 (lower-right, r=10.5 px)
    (1, 0.61, 0.89, False, 0.0, 2),    # 25
)

# 44 outward-oriented axon edges: (src_idx, dst_idx, phase_offset, has_pulse)
_SALVATION_NEURAL_EDGES: tuple[tuple[int, int, float, bool], ...] = (
    # Left (22)
    (0, 4, 0.05, True),
    (0, 5, 0.18, True),
    (1, 5, 0.31, True),
    (1, 6, 0.44, True),
    (2, 6, 0.57, True),
    (2, 7, 0.70, True),
    (3, 7, 0.83, True),
    (3, 8, 0.24, True),
    (4, 5, 0.52, False),
    (4, 9, 0.65, True),
    (5, 9, 0.78, True),
    (5, 10, 0.91, False),
    (6, 10, 0.14, True),
    (6, 7, 0.27, False),
    (7, 10, 0.40, False),
    (7, 11, 0.53, True),
    (8, 11, 0.66, True),
    (8, 12, 0.79, False),
    (9, 10, 0.92, False),
    (11, 12, 0.08, False),
    (5, 6, 0.36, False),
    (7, 8, 0.61, False),
    # Right (22)
    (13, 17, 0.11, True),
    (13, 18, 0.24, True),
    (14, 18, 0.37, True),
    (14, 19, 0.50, True),
    (15, 19, 0.63, True),
    (15, 20, 0.76, True),
    (16, 20, 0.89, True),
    (16, 21, 0.30, True),
    (17, 18, 0.58, False),
    (17, 22, 0.71, True),
    (18, 22, 0.84, True),
    (18, 23, 0.97, False),
    (19, 23, 0.20, True),
    (19, 20, 0.33, False),
    (20, 23, 0.46, False),
    (20, 24, 0.59, True),
    (21, 24, 0.72, True),
    (21, 25, 0.85, False),
    (22, 23, 0.98, False),
    (24, 25, 0.14, False),
    (18, 19, 0.42, False),
    (20, 21, 0.68, False),
)


class _StatusDot(QWidget):
    """Subtle glowing 8x8 semantic status indicator dot for the minimalist Core Stage header."""

    _TONE_COLORS: dict[str, tuple[str, bool]] = {
        "active": ("#37e8c6", True),
        "idle": ("#4b7370", False),
        "confirm": ("#f5b84c", True),
        "error": ("#ef6363", True),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tone = "idle"
        self.setFixedSize(10, 10)

    def set_tone(self, tone: str) -> None:
        norm = tone if tone in self._TONE_COLORS else "idle"
        if norm != self._tone:
            self._tone = norm
            self.update()

    def paintEvent(self, event) -> None:
        hex_col, glow = self._TONE_COLORS.get(self._tone, ("#4b7370", False))
        col = QColor(hex_col)
        cx, cy = self.width() * 0.5, self.height() * 0.5
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(Qt.NoPen)
            if glow:
                halo = QColor(col)
                halo.setAlpha(68)
                p.setBrush(halo)
                p.drawEllipse(QPointF(cx, cy), 4.8, 4.8)
            p.setBrush(col)
            p.drawEllipse(QPointF(cx, cy), 3.3, 3.3)


class _NavFlowLayout(QLayout):
    """Responsive single-row -> multi-row flow layout preventing horizontal clipping on narrow widths."""

    def __init__(self, parent=None, *, margin_h: int = 10, margin_v: int = 5, h_spacing: int = 4, v_spacing: int = 4):
        super().__init__(parent)
        self._items: list = []
        self._h_space = int(h_spacing)
        self._v_space = int(v_spacing)
        self.setContentsMargins(margin_h, margin_v, margin_h, margin_v)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, max(1, width), 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize(0, 0)
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        for item in self._items:
            w_hint = item.sizeHint()
            next_x = x + w_hint.width() + self._h_space
            if next_x - self._h_space > eff.right() + 1 and line_h > 0:
                x = eff.x()
                y = y + line_h + self._v_space
                next_x = x + w_hint.width() + self._h_space
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), w_hint))
            x = next_x
            line_h = max(line_h, w_hint.height())
        return (y + line_h - rect.y()) + m.bottom()


class _SpotlightScrollArea(QScrollArea):
    """Compact auto-sizing container for the single-reply Spotlight or Welcome card (stretch=0)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self._max_cap = 220
        self.setMaximumHeight(self._max_cap)

    def set_max_cap(self, cap: int) -> None:
        val = max(60, int(cap))
        if val != self._max_cap:
            self._max_cap = val
            self.setMaximumHeight(self._max_cap)
            self.updateGeometry()

    def minimumSizeHint(self) -> QSize:
        sh = super().minimumSizeHint()
        return QSize(min(sh.width(), 240), min(sh.height(), 36))

    def sizeHint(self) -> QSize:
        w = self.widget()
        if w is not None and w.layout() is not None:
            w.layout().activate()
            vp_w = self.viewport().width()
            probe_w = vp_w if vp_w > 120 else 560
            sh_h = w.sizeHint().height()
            if w.hasHeightForWidth():
                content_h = max(sh_h, w.heightForWidth(probe_w))
            else:
                content_h = sh_h
            h = min(self._max_cap, max(32, content_h + 10))
            return QSize(min(620, w.sizeHint().width()), h)
        return super().sizeHint()


class _AttentionScrollArea(QScrollArea):
    """Bounded auto-sizing scroll container for active attention cards (never clips on 1280x552)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self._max_cap = 270
        self.setMaximumHeight(self._max_cap)

    def set_max_cap(self, cap: int) -> None:
        self._max_cap = max(80, int(cap))
        self.setMaximumHeight(self._max_cap)
        self.updateGeometry()

    def minimumSizeHint(self) -> QSize:
        sh = super().minimumSizeHint()
        return QSize(sh.width(), min(sh.height(), 56))

    def sizeHint(self) -> QSize:
        w = self.widget()
        if w is not None and w.layout() is not None:
            w.layout().activate()
            vp_w = self.viewport().width()
            probe_w = vp_w if vp_w > 100 else 620
            sh_h = w.sizeHint().height()
            hfw_h = w.heightForWidth(probe_w) if w.hasHeightForWidth() else sh_h
            content_h = max(sh_h, hfw_h, w.minimumSizeHint().height())
            h = min(self._max_cap, max(36, content_h + 12))
            return QSize(w.sizeHint().width(), h)
        return super().sizeHint()


class StageDrawer(QFrame):
    """Slide-out right glass drawer ("История и таймер" | "Что я умею") overlaying Core Stage."""

    close_requested = Signal()
    command_requested = Signal(str)
    open_reminders_requested = Signal()
    open_learning_requested = Signal()
    history_insert_requested = Signal(str)

    _HELP_CATEGORIES: tuple[tuple[str, tuple[tuple[str, str], ...], str], ...] = (
        (
            "Обращение и диалог 60 с",
            (
                ("Скайнет, сколько времени", "сколько времени"),
                ("Ответы без «Скайнет» 60 с", "повтори, какая погода"),
                ("Скайнет, замолчи", "замолчи"),
            ),
            "",
        ),
        (
            "Живая диктовка 3.0 на лету",
            (
                ("Скайнет, включи диктовку", "включи диктовку"),
                ("Новая строка", "новая строка"),
                ("Заверши диктовку", "заверши диктовку"),
            ),
            "",
        ),
        (
            "Окна, программы и очереди",
            (
                ("Открой блокнот и калькулятор", "открой блокнот и калькулятор"),
                ("Закрой вебшторм", "закрой вебшторм"),
                ("Сверни окно", "сверни окно"),
                ("Сделай скриншот", "сделай скриншот"),
                ("Начни запись экрана", "начни запись экрана"),
            ),
            "",
        ),
        (
            "Личные сценарии (макросы)",
            (
                ("Выполни сценарий начинаем работу", "выполни сценарий начинаем работу"),
            ),
            "learning",
        ),
        (
            "Музыка, звук, таймеры и быт",
            (
                ("Включи музыку", "включи музыку"),
                ("Следующий трек", "следующий трек"),
                ("Громкость на 40 процентов", "громкость на 40 процентов"),
                ("Таймер на 5 минут", "поставь таймер на 5 минут"),
                ("Напомни завтра в 9 утра купить хлеб", "напомни завтра в 9 утра купить хлеб"),
                ("Какая погода", "какая погода"),
            ),
            "",
        ),
        (
            "Туннели и обновления",
            (
                ("Подними туннель Аламан", "подними туннель аламан"),
                ("Статус туннеля", "статус туннеля"),
                ("Останови туннель", "останови туннель"),
                ("Проверь обновления", "проверь обновления"),
            ),
            "",
        ),
    )

    CORNER_RADIUS = 20.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StageDrawer")
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self._mode: str = "history"
        self._rendered_reminders_sig: tuple | None = None
        self._rendered_history_sig: tuple | None = None
        self.timer_preset_buttons: dict[int, QPushButton] = {}
        self.history_items: list[QFrame] = []
        self.reminder_items: list[QFrame] = []
        self.help_cards: list[tuple[QFrame, str, list[tuple[QPushButton, str]]]] = []
        self._help_dividers: list[QFrame | None] = []
        self.help_example_buttons: list[QPushButton] = []

        def _make_divider(p_widget: QWidget) -> QFrame:
            div = QFrame(p_widget)
            div.setObjectName("DrawerDivider")
            div.setFixedHeight(1)
            return div

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 14, 14)
        root.setSpacing(10)

        # Drawer header
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.title_label = QLabel("История и таймер", self)
        self.title_label.setStyleSheet("font-size: 14.5px; font-weight: 600; color: #eff8f6;")
        self.btn_close = QPushButton("", self)
        self.btn_close.setObjectName("DrawerCloseBtn")
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.setIconSize(QSize(13, 13))
        self.btn_close.setIcon(make_icon("close", 13, "#a8c6c2"))
        self.btn_close.setAccessibleName("Закрыть панель")
        self.btn_close.setToolTip("Закрыть панель")
        self.btn_close.clicked.connect(self.close_requested)
        head.addWidget(self.title_label, 1)
        head.addWidget(self.btn_close)
        root.addLayout(head)
        root.addWidget(_make_divider(self))

        # Mode switcher stack inside the single right glass drawer
        self._mode_stack = QStackedWidget(self)
        self._mode_stack.setStyleSheet("background: transparent;")
        root.addWidget(self._mode_stack, 1)

        # Scrollable history & timer content (guarantees 0 clipping on 1280x552 and 125% DPI)
        self.scroll = QScrollArea(self._mode_stack)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("background: transparent;")
        self.scroll.viewport().setAutoFillBackground(False)
        body = QWidget(self.scroll)
        body.setStyleSheet("background: transparent;")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 2, 4, 12)
        bl.setSpacing(12)
        self.scroll.setWidget(body)
        self._mode_stack.addWidget(self.scroll)

        # Help mode ("Что я умею")
        help_page = QWidget(self._mode_stack)
        help_page.setStyleSheet("background: transparent;")
        hpl = QVBoxLayout(help_page)
        hpl.setContentsMargins(0, 0, 0, 0)
        hpl.setSpacing(10)
        self.help_search_edit = QLineEdit(help_page)
        self.help_search_edit.setObjectName("DrawerSearchEdit")
        self.help_search_edit.setPlaceholderText("Найти команду или пример…")
        self.help_search_edit.textChanged.connect(self._filter_help_cards)
        hpl.addWidget(self.help_search_edit)

        self.help_scroll = QScrollArea(help_page)
        self.help_scroll.setWidgetResizable(True)
        self.help_scroll.setFrameShape(QFrame.NoFrame)
        self.help_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.help_scroll.setStyleSheet("background: transparent;")
        self.help_scroll.viewport().setAutoFillBackground(False)
        help_body = QWidget(self.help_scroll)
        help_body.setStyleSheet("background: transparent;")
        hbl = QVBoxLayout(help_body)
        hbl.setContentsMargins(0, 2, 4, 12)
        hbl.setSpacing(10)
        self.help_scroll.setWidget(help_body)
        hpl.addWidget(self.help_scroll, 1)

        self.help_empty_label = QLabel("По вашему запросу примеров не найдено", help_body)
        self.help_empty_label.setObjectName("MutedNote")
        self.help_empty_label.setWordWrap(True)
        self.help_empty_label.hide()
        hbl.addWidget(self.help_empty_label)

        self.btn_help_open_learning: QPushButton | None = None
        for cat_idx, (cat_title, examples, extra_action) in enumerate(self._HELP_CATEGORIES):
            div = _make_divider(help_body) if cat_idx > 0 else None
            if div is not None:
                hbl.addWidget(div)
            section = QFrame(help_body)
            section.setObjectName("DrawerSection")
            cl = QVBoxLayout(section)
            cl.setContentsMargins(0, 2, 0, 2)
            cl.setSpacing(6)
            cap = QLabel(cat_title.upper(), section)
            cap.setObjectName("SectionCap")
            cl.addWidget(cap)
            ex_entries: list[tuple[QPushButton, str]] = []
            for label, cmd in examples:
                btn = QPushButton(f"«{label}»", section)
                btn.setObjectName("HelpExampleBtn")
                btn.setToolTip("Подставить команду в строку ввода")
                btn.clicked.connect(lambda _c=False, c=cmd: self.history_insert_requested.emit(c))
                cl.addWidget(btn)
                ex_entries.append((btn, f"{label} {cmd}".lower()))
                self.help_example_buttons.append(btn)
            if extra_action == "learning":
                btn_learn = QPushButton("Открыть раздел «Обучение» →", section)
                btn_learn.setObjectName("DrawerPresetBtn")
                btn_learn.clicked.connect(self.open_learning_requested)
                cl.addWidget(btn_learn)
                self.btn_help_open_learning = btn_learn
            hbl.addWidget(section)
            self.help_cards.append((section, cat_title.lower(), ex_entries))
            self._help_dividers.append(div)
        hbl.addStretch(1)
        self._mode_stack.addWidget(help_page)

        # 1. Quick Timer Section (airy, zero PanelCard cage)
        t_sec = QFrame(body)
        t_sec.setObjectName("DrawerSection")
        tl = QVBoxLayout(t_sec)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(8)
        t_cap = QLabel("БЫСТРЫЙ ТАЙМЕР", t_sec)
        t_cap.setObjectName("SectionCap")
        tl.addWidget(t_cap)

        t_row = QHBoxLayout()
        t_row.setContentsMargins(0, 0, 0, 0)
        t_row.setSpacing(6)
        self.timer_icon_lbl = QLabel(t_sec)
        self.timer_icon_lbl.setFixedSize(18, 18)
        self.timer_icon_lbl.setAlignment(Qt.AlignCenter)
        self.timer_icon_lbl.setPixmap(make_pixmap("timer", 16, "#7aeedc"))
        self.timer_icon_lbl.hide()
        self.timer_display = QLabel("Таймер не запущен", t_sec)
        self.timer_display.setTextFormat(Qt.PlainText)
        self.timer_display.setWordWrap(True)
        self.timer_display.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.timer_display.setStyleSheet("color: #96b0ac; font-size: 12.5px; font-weight: 600;")
        self.btn_reset_timer = QPushButton("Сбросить", t_sec)
        self.btn_reset_timer.setObjectName("DangerBtn")
        self.btn_reset_timer.setStyleSheet("padding: 4px 10px; font-size: 11.5px; border-radius: 12px;")
        self.btn_reset_timer.setEnabled(False)
        self.btn_reset_timer.clicked.connect(lambda: self.command_requested.emit("отмени таймер"))
        t_row.addWidget(self.timer_icon_lbl, 0, Qt.AlignVCenter)
        t_row.addWidget(self.timer_display, 1)
        t_row.addWidget(self.btn_reset_timer)
        tl.addLayout(t_row)

        preset_grid = QGridLayout()
        preset_grid.setContentsMargins(0, 0, 0, 0)
        preset_grid.setSpacing(7)
        for idx, mins in enumerate((1, 5, 10, 15)):
            btn = QPushButton(f"{mins} мин", t_sec)
            btn.setObjectName("DrawerPresetBtn")
            btn.clicked.connect(lambda _c=False, m=mins: self.command_requested.emit(f"поставь таймер на {m} минут"))
            preset_grid.addWidget(btn, idx // 2, idx % 2)
            self.timer_preset_buttons[mins] = btn
        tl.addLayout(preset_grid)
        bl.addWidget(t_sec)
        bl.addWidget(_make_divider(body))

        # 2. Upcoming Reminders Section (airy, zero PanelCard cage)
        r_sec = QFrame(body)
        r_sec.setObjectName("DrawerSection")
        rl = QVBoxLayout(r_sec)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(7)
        r_head = QHBoxLayout()
        r_head.setContentsMargins(0, 0, 0, 0)
        r_cap = QLabel("БЛИЖАЙШИЕ НАПОМИНАНИЯ", r_sec)
        r_cap.setObjectName("SectionCap")
        self.unread_badge = QLabel("", r_sec)
        self.unread_badge.setObjectName("FeedBadge")
        self.unread_badge.setProperty("tone", "warn")
        self.unread_badge.hide()
        r_head.addWidget(r_cap, 1)
        r_head.addWidget(self.unread_badge)
        rl.addLayout(r_head)

        self.reminders_empty_label = QLabel("Нет запланированных напоминаний", r_sec)
        self.reminders_empty_label.setObjectName("MutedNote")
        self.reminders_empty_label.setWordWrap(True)
        rl.addWidget(self.reminders_empty_label)

        self.reminders_list_layout = QVBoxLayout()
        self.reminders_list_layout.setContentsMargins(0, 0, 0, 0)
        self.reminders_list_layout.setSpacing(6)
        rl.addLayout(self.reminders_list_layout)

        self.btn_all_reminders = QPushButton("Все напоминания →", r_sec)
        self.btn_all_reminders.setObjectName("DrawerPresetBtn")
        self.btn_all_reminders.clicked.connect(self.open_reminders_requested)
        rl.addWidget(self.btn_all_reminders)
        bl.addWidget(r_sec)
        bl.addWidget(_make_divider(body))

        # 3. Session History Section (airy, zero PanelCard cage)
        h_sec = QFrame(body)
        h_sec.setObjectName("DrawerSection")
        hl = QVBoxLayout(h_sec)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(7)
        h_head = QHBoxLayout()
        h_head.setContentsMargins(0, 0, 0, 0)
        h_cap = QLabel("ИСТОРИЯ СЕАНСА", h_sec)
        h_cap.setObjectName("SectionCap")
        self.history_count_label = QLabel("0", h_sec)
        self.history_count_label.setObjectName("MutedNote")
        h_head.addWidget(h_cap, 1)
        h_head.addWidget(self.history_count_label)
        hl.addLayout(h_head)

        self.history_empty_label = QLabel("История команд пуста", h_sec)
        self.history_empty_label.setObjectName("MutedNote")
        self.history_empty_label.setWordWrap(True)
        hl.addWidget(self.history_empty_label)

        self.history_list_layout = QVBoxLayout()
        self.history_list_layout.setContentsMargins(0, 0, 0, 0)
        self.history_list_layout.setSpacing(6)
        hl.addLayout(self.history_list_layout)
        bl.addWidget(h_sec)

        bl.addStretch(1)
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def paintEvent(self, event) -> None:
        w, h = float(self.width()), float(self.height())
        if w <= 1.0 or h <= 1.0:
            return
        r = self.CORNER_RADIUS
        rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, r, r)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            grad = QLinearGradient(0.0, rect.top(), 0.0, rect.bottom())
            grad.setColorAt(0.0, QColor(13, 24, 37, 246))
            grad.setColorAt(0.52, QColor(11, 20, 32, 248))
            grad.setColorAt(1.0, QColor(9, 17, 27, 250))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawPath(clip_path)

            p.save()
            p.setClipPath(clip_path)
            sheen = QLinearGradient(0.0, rect.top(), 0.0, rect.top() + 56.0)
            sheen.setColorAt(0.0, QColor(255, 255, 255, 18))
            sheen.setColorAt(0.45, QColor(168, 245, 232, 8))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), 56.0), sheen)
            p.restore()

            p.setPen(QPen(QColor(102, 232, 212, 74), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(clip_path)

    @property
    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        want = "help" if mode == "help" else "history"
        self._mode = want
        if want == "help":
            self.title_label.setText("Что я умею")
            self._mode_stack.setCurrentIndex(1)
            self._filter_help_cards(self.help_search_edit.text())
        else:
            self.title_label.setText("История и таймер")
            self._mode_stack.setCurrentIndex(0)

    def _filter_help_cards(self, query: str) -> None:
        q = str(query or "").strip().lower()
        visible_any = False
        for idx, (card, cat_low, ex_entries) in enumerate(self.help_cards):
            cat_hit = bool(q) and q in cat_low
            card_hit = False
            for btn, search_blob in ex_entries:
                show_btn = (not q) or cat_hit or (q in search_blob)
                btn.setVisible(show_btn)
                if show_btn:
                    card_hit = True
            show_card = (not q) or cat_hit or card_hit
            div = self._help_dividers[idx] if idx < len(self._help_dividers) else None
            if div is not None:
                div.setVisible(show_card and visible_any)
            card.setVisible(show_card)
            if show_card:
                visible_any = True
        self.help_empty_label.setVisible(not visible_any)

    def apply_live_data(self, state: UIState) -> None:
        rem = getattr(state, "timer_remaining_sec", None)
        if rem is not None:
            span = _format_timer_span(rem)
            self.timer_icon_lbl.setVisible(True)
            self.timer_display.setText(span)
            self.timer_display.setStyleSheet(
                'font-family: "Cascadia Mono", "Consolas", monospace; '
                "font-size: 20px; font-weight: 700; color: #9af8e8;"
            )
            self.btn_reset_timer.setEnabled(True)
        else:
            self.timer_icon_lbl.setVisible(False)
            self.timer_display.setText("Таймер не запущен")
            self.timer_display.setStyleSheet("color: #96b0ac; font-size: 12.5px; font-weight: 600;")
            self.btn_reset_timer.setEnabled(False)

        unread = int(getattr(state, "unread_count", 0) or 0)
        self.unread_badge.setVisible(unread > 0)
        if unread > 0:
            self.unread_badge.setText(f"Новых: {unread}")

        upcoming = tuple(getattr(state, "upcoming_reminders", ()) or ())
        if upcoming != self._rendered_reminders_sig:
            self._rendered_reminders_sig = upcoming
            self.reminder_items.clear()
            while self.reminders_list_layout.count():
                item = self.reminders_list_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            self.reminders_empty_label.setVisible(len(upcoming) == 0)
            for status, when, body_txt in upcoming[:3]:
                row = QFrame(self)
                row.setObjectName("DrawerTile")
                row.setAttribute(Qt.WA_StyledBackground, True)
                row.setAttribute(Qt.WA_Hover, True)
                row_lay = QVBoxLayout(row)
                row_lay.setContentsMargins(10, 7, 10, 7)
                row_lay.setSpacing(2)
                dot = "● Сработало" if status == "due" else "○ Ожидает"
                col = "#ffe19e" if status == "due" else "#8adfd2"
                meta = QLabel(f"{dot} · {when}", row)
                meta.setTextFormat(Qt.PlainText)
                meta.setStyleSheet(f"color: {col}; font-size: 10.5px; font-weight: 600; border: none; background: transparent;")
                txt = QLabel(body_txt, row)
                txt.setTextFormat(Qt.PlainText)
                txt.setWordWrap(True)
                txt.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                txt.setStyleSheet("color: #eaf4f2; font-size: 12px; border: none; background: transparent;")
                row_lay.addWidget(meta)
                row_lay.addWidget(txt)
                self.reminders_list_layout.addWidget(row)
                row.show()
                self.reminder_items.append(row)

    def apply_state(self, state: UIState) -> None:
        self.apply_live_data(state)
        self.history_count_label.setText(str(len(state.journal)))
        hist_entries = state.journal[:15]
        hist_sig = tuple((e.timestamp, e.command, e.status, e.tone, getattr(e, "source", "text")) for e in hist_entries)
        if hist_sig != self._rendered_history_sig:
            self._rendered_history_sig = hist_sig
            self.history_items.clear()
            while self.history_list_layout.count():
                item = self.history_list_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            self.history_empty_label.setVisible(len(hist_entries) == 0)
            for entry in hist_entries:
                row = QFrame(self)
                row.setObjectName("DrawerTile")
                row.setAttribute(Qt.WA_StyledBackground, True)
                row.setAttribute(Qt.WA_Hover, True)
                rl = QHBoxLayout(row)
                rl.setContentsMargins(10, 7, 8, 7)
                rl.setSpacing(6)
                txt_col = QVBoxLayout()
                txt_col.setContentsMargins(0, 0, 0, 0)
                txt_col.setSpacing(2)
                src = getattr(entry, "source", "text")
                cmd_row = QHBoxLayout()
                cmd_row.setContentsMargins(0, 0, 0, 0)
                cmd_row.setSpacing(5)
                if src == "voice":
                    src_ico = QLabel(row)
                    src_ico.setFixedSize(13, 13)
                    src_ico.setPixmap(make_pixmap("mic", 12, "#7beadf"))
                    src_ico.setStyleSheet("border: none; background: transparent;")
                    cmd_row.addWidget(src_ico, 0, Qt.AlignTop)
                cmd_lbl = QLabel(entry.command, row)
                cmd_lbl.setTextFormat(Qt.PlainText)
                cmd_lbl.setWordWrap(True)
                cmd_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                cmd_lbl.setStyleSheet("color: #eef8f6; font-size: 12px; font-weight: 600; border: none; background: transparent;")
                cmd_row.addWidget(cmd_lbl, 1)
                src_tag = "Голос · " if src == "voice" else ""
                sub_lbl = QLabel(f"{entry.timestamp} · {src_tag}{entry.status}", row)
                sub_lbl.setTextFormat(Qt.PlainText)
                sub_lbl.setStyleSheet("color: #8ca8a4; font-size: 10.5px; border: none; background: transparent;")
                txt_col.addLayout(cmd_row)
                txt_col.addWidget(sub_lbl)
                btn_repeat = QPushButton("", row)
                btn_repeat.setObjectName("IconBtn")
                btn_repeat.setCursor(Qt.PointingHandCursor)
                btn_repeat.setFixedSize(26, 24)
                btn_repeat.setIconSize(QSize(13, 13))
                btn_repeat.setIcon(make_icon("undo", 13, "#9ec4be"))
                btn_repeat.setAccessibleName("Подставить команду в строку ввода")
                btn_repeat.setToolTip("Подставить команду в строку ввода")
                btn_repeat.clicked.connect(lambda _c=False, c=entry.command: self.history_insert_requested.emit(c))
                rl.addLayout(txt_col, 1)
                rl.addWidget(btn_repeat, 0, Qt.AlignVCenter)
                self.history_list_layout.addWidget(row)
                row.show()
                self.history_items.append(row)


class ExpandedWindow(QWidget):
    to_compact_requested = Signal()
    submit_requested = Signal(str, str)
    draft_changed = Signal(str)
    approve_requested = Signal(str)
    reject_requested = Signal(str)
    clarify_option_requested = Signal(str, str)
    dismiss_clarify_requested = Signal(str)
    return_to_plan_requested = Signal()
    cancel_first_plan_requested = Signal(str)
    interrupt_requested = Signal()
    toggle_voice_requested = Signal()
    stop_recording_requested = Signal()
    behavior_toggle_requested = Signal()
    settings_save_requested = Signal()
    open_memory_requested = Signal()
    switch_to_classic_requested = Signal()
    teach_phrase_requested = Signal()
    page_selected = Signal(str)
    push_to_talk_requested = Signal()
    spoken_mode_cycle_requested = Signal()
    edit_decision_in_input_requested = Signal(str)
    cancel_background_requested = Signal()
    dictation_apply_requested = Signal(str, str, str)
    dictation_cancel_requested = Signal(str)
    suggestion_run_requested = Signal()
    suggestion_edit_requested = Signal()
    suggestion_teach_requested = Signal()
    suggestion_dismiss_requested = Signal()
    quick_action_requested = Signal(str)

    def __init__(self, parent=None, *, animated: bool = True):
        super().__init__(parent)
        if parent is None:
            self.setWindowFlag(Qt.Window, True)
            self.setWindowFlag(Qt.WindowTitleHint, True)
            self.setWindowFlag(Qt.WindowSystemMenuHint, True)
            self.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
            self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
            self.setWindowFlag(Qt.WindowCloseButtonHint, True)
            self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setMaximumSize(16777215, 16777215)
        self.setObjectName("SkynetExpandedWindow")
        self.setWindowTitle(f"SkynetVS {lab_release.VERSION}")
        self.setStyleSheet(DESKTOP_QSS)
        self._animated = bool(animated)
        self._smoke_mode = False
        self._dwm_applied_hwnd: int = 0
        self._workarea = QRect(0, 0, 1536, 816)
        self._initial_workarea_applied: bool = False
        self._user_resized_custom: bool = False
        self._in_workarea_apply: bool = False
        self._default_workarea_size: QSize = QSize(1180, 660)
        self._current_page = "commands"
        self._last_secondary_page = "settings"
        self._stage_aura = "idle"
        self._mounted_orb: QWidget | None = None
        self._rendered_decision_key: tuple[str, str, str] | None = None
        self.card_id = ""
        self._rendered_clarify_key: tuple | None = None
        self._dictation_uid = ""
        self._dictation_skill = ""
        self._rendered_quick_actions_key: tuple[tuple[str, str], ...] = ()
        self.quick_action_buttons: dict[str, QPushButton] = {}
        self._rendered_journal_sig: tuple | None = None
        self._rendered_attention_sig: tuple | None = None
        self.feed_cards: list[QFrame] = []
        self.example_buttons: list[QPushButton] = []
        self._ptt_active: bool | None = None
        self._last_voice_allowed: bool | None = None
        self._last_spoken_mode: str | None = None
        self._last_drawer_badge: bool | None = None
        self._close_handler = None
        self._production_mode = False
        self.sidebar = None
        self._any_attention_cached = False
        self._compact_orb_for_attention = False
        self._last_low_height: bool | None = None
        self._last_orb_center: tuple[int, int] | None = None
        self._show_stage_hud: bool = True
        self._orb_style: str = "salvation_ruby"
        self._orb_voice_wave: bool = True
        self._stage_neural_bg: bool = True
        self._neural_phase: float = 0.0
        self._neural_activity: float = 0.0
        self._neural_tick_count: int = 0
        self._connected_orb_tick: QWidget | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Minimalist Seamless Top Header
        self.header = QFrame(self)
        self.header.setObjectName("DeskHeader")
        self.header.setProperty("stageMode", True)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(14, 8, 14, 6)
        hl.setSpacing(8)
        self._header_layout = hl

        # Compact Orb slot in header (visible ONLY on secondary pages)
        self.header_orb_slot = QWidget(self.header)
        self.header_orb_slot.setFixedSize(46, 46)
        self.header_orb_slot_layout = QHBoxLayout(self.header_orb_slot)
        self.header_orb_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.header_orb_slot_layout.setAlignment(Qt.AlignCenter)
        self.header_orb_slot.hide()
        hl.addWidget(self.header_orb_slot)

        self.status_dot = _StatusDot(self.header)
        hl.addWidget(self.status_dot, 0, Qt.AlignVCenter)

        self.brand_label = QLabel("SkynetVS", self.header)
        self.brand_label.setObjectName("BrandMark")
        hl.addWidget(self.brand_label, 0, Qt.AlignVCenter)

        self.brand_sep = QLabel("·", self.header)
        self.brand_sep.setStyleSheet("color: #5b7b78; font-size: 13px; font-weight: 600;")
        hl.addWidget(self.brand_sep, 0, Qt.AlignVCenter)

        self.voice_title = QLabel("Покой", self.header)
        self.voice_title.setStyleSheet("font-size: 12.5px; font-weight: 500; color: #9ec0bc;")
        hl.addWidget(self.voice_title, 0, Qt.AlignVCenter)

        # Hidden at rest when Mic.OFF; shown immediately when mic is open or in error/unknown!
        self.mic_pill = QLabel("Микрофон выключен", self.header)
        self.mic_pill.setObjectName("StatusPill")
        self.mic_pill.hide()
        hl.addWidget(self.mic_pill, 0, Qt.AlignVCenter)

        self.mic_meter = MicLevelMeter(self.header, detailed=False)
        self.mic_meter.hide()
        hl.addWidget(self.mic_meter, 0, Qt.AlignVCenter)

        self.decision_pill = QPushButton("Ожидает решения", self.header)
        self.decision_pill.setObjectName("StatusPill")
        self.decision_pill.setProperty("decisionTone", True)
        self.decision_pill.setCursor(Qt.PointingHandCursor)
        self.decision_pill.setToolTip("Вернуться на Сцену Ядра к карточке подтверждения")
        self.decision_pill.clicked.connect(self._on_decision_pill_clicked)
        self.decision_pill.hide()
        hl.addWidget(self.decision_pill, 0, Qt.AlignVCenter)

        # Hidden compatibility label kept synced
        self.perm_pill = QLabel("Голос выключен", self.header)
        self.perm_pill.setObjectName("StatusPill")
        self.perm_pill.hide()

        # Independent Recording status & Stop button in header
        self.rec_bar = QFrame(self.header)
        self.rec_bar.setObjectName("RecBar")
        rbl = QHBoxLayout(self.rec_bar)
        rbl.setContentsMargins(8, 2, 5, 2)
        rbl.setSpacing(6)
        self.rec_label = QLabel("● Идёт запись · 00:00", self.rec_bar)
        self.rec_label.setStyleSheet("color:#ffdce0;font-weight:600;font-size:11px;")
        self.btn_stop_rec = QPushButton("Остановить запись", self.rec_bar)
        self.btn_stop_rec.setObjectName("DangerBtn")
        self.btn_stop_rec.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        rbl.addWidget(self.rec_label)
        rbl.addWidget(self.btn_stop_rec)
        self.rec_bar.hide()
        hl.addWidget(self.rec_bar, 0, Qt.AlignVCenter)

        self.btn_interrupt = QPushButton("Прервать", self.header)
        self.btn_interrupt.setObjectName("DangerBtn")
        self.btn_interrupt.setIcon(make_icon("stop", 12, "#ffc5cc"))
        self.btn_interrupt.setIconSize(QSize(12, 12))
        self.btn_interrupt.setStyleSheet("padding: 4px 10px; font-size: 11.5px; border-radius: 12px;")
        self.btn_interrupt.setEnabled(False)
        self.btn_interrupt.hide()
        hl.addWidget(self.btn_interrupt, 0, Qt.AlignVCenter)

        hl.addStretch(1)

        # Right side: concise Standby pill + 3 compact square monochrome vector glass buttons
        self.btn_voice = QPushButton("Дежурство", self.header)
        self.btn_voice.setObjectName("HeaderVoiceBtn")
        self.btn_voice.setIconSize(QSize(14, 14))
        self.btn_voice.setIcon(make_icon("mic_off", 14, "#85a6a2"))
        self.btn_voice.setProperty("voiceActive", False)
        self.btn_voice.setToolTip("Включить дежурный микрофон по фразе «Скайнет»")

        self.btn_help = QPushButton("", self.header)
        self.btn_help.setObjectName("HeaderIconBtn")
        self.btn_help.setFixedSize(32, 30)
        self.btn_help.setIconSize(QSize(15, 15))
        self.btn_help.setIcon(make_icon("help", 15, "#c9e2de"))
        self.btn_help.setCheckable(True)
        self.btn_help.setAccessibleName("Что я умею")
        self.btn_help.setToolTip("Что я умею — справочник голосовых команд")

        self.btn_drawer = QPushButton("", self.header)
        self.btn_drawer.setObjectName("HeaderIconBtn")
        self.btn_drawer.setFixedSize(32, 30)
        self.btn_drawer.setIconSize(QSize(15, 15))
        self.btn_drawer.setIcon(make_icon("drawer", 15, "#c9e2de"))
        self.btn_drawer.setCheckable(True)
        self.btn_drawer.setAccessibleName("История и таймер")
        self.btn_drawer.setToolTip("История, таймер и напоминания")

        self.btn_sections = QPushButton("", self.header)
        self.btn_sections.setObjectName("HeaderIconBtn")
        self.btn_sections.setFixedSize(32, 30)
        self.btn_sections.setIconSize(QSize(15, 15))
        self.btn_sections.setIcon(make_icon("sections", 15, "#c9e2de"))
        self.btn_sections.setAccessibleName("Разделы")
        self.btn_sections.setToolTip("Рабочие разделы")

        self.btn_settings = QPushButton("", self.header)
        self.btn_settings.setObjectName("HeaderIconBtn")
        self.btn_settings.setFixedSize(32, 30)
        self.btn_settings.setIconSize(QSize(15, 15))
        self.btn_settings.setIcon(make_icon("settings", 15, "#c9e2de"))
        self.btn_settings.setAccessibleName("Настройки")
        self.btn_settings.setToolTip("Настройки")

        self.btn_to_compact = QPushButton("", self.header)
        self.btn_to_compact.setObjectName("HeaderIconBtn")
        self.btn_to_compact.setFixedSize(32, 30)
        self.btn_to_compact.setIconSize(QSize(15, 15))
        self.btn_to_compact.setIcon(make_icon("sphere", 15, "#c9e2de"))
        self.btn_to_compact.setAccessibleName("Свернуть в сферу")
        self.btn_to_compact.setToolTip("Свернуть в парящую 3D-сферу")

        # Hidden compatibility buttons (never visible in UI 3.0)
        self.btn_mode = QPushButton("Режим Б", self.header)
        self.btn_mode.hide()
        self.btn_classic_ui = QPushButton("Прежний интерфейс", self)
        self.btn_classic_ui.clicked.connect(self.switch_to_classic_requested)
        self.btn_classic_ui.hide()
        self.sidebar_footer = QLabel("SkynetVS Desktop", self)
        self.sidebar_footer.hide()

        hl.addWidget(self.btn_voice, 0, Qt.AlignVCenter)
        hl.addWidget(self.btn_help, 0, Qt.AlignVCenter)
        hl.addWidget(self.btn_drawer, 0, Qt.AlignVCenter)
        hl.addWidget(self.btn_sections, 0, Qt.AlignVCenter)
        hl.addWidget(self.btn_settings, 0, Qt.AlignVCenter)
        hl.addWidget(self.btn_to_compact, 0, Qt.AlignVCenter)
        root.addWidget(self.header)

        # 2. Persistent Independent Mic Warning Banner (NEVER overwritten by service notes!)
        self.warning_banner = QFrame(self)
        self.warning_banner.setObjectName("WarningBanner")
        wbl = QHBoxLayout(self.warning_banner)
        wbl.setContentsMargins(14, 5, 14, 5)
        self.warning_label = QLabel("", self.warning_banner)
        self.warning_label.setObjectName("WarningText")
        self.warning_label.setWordWrap(True)
        wbl.addWidget(self.warning_label, 1)
        self.warning_banner.hide()
        root.addWidget(self.warning_banner)

        # 3. Secondary Sections Horizontal Navigation Bar (hidden on "commands" Core Stage!)
        self.section_nav_bar = QFrame(self)
        self.section_nav_bar.setObjectName("SectionNavBar")
        snl = _NavFlowLayout(self.section_nav_bar, margin_h=8, margin_v=5, h_spacing=3, v_spacing=4)

        self.btn_back_to_stage = QPushButton("← На сцену", self.section_nav_bar)
        self.btn_back_to_stage.setObjectName("BackStageBtn")
        self.btn_back_to_stage.clicked.connect(lambda: self.select_page("commands"))
        snl.addWidget(self.btn_back_to_stage)

        nav_sep = QFrame(self.section_nav_bar)
        nav_sep.setFixedSize(1, 20)
        nav_sep.setStyleSheet("background-color: rgba(136, 196, 188, 45);")
        snl.addWidget(nav_sep)

        self._nav_buttons: dict[str, QPushButton] = {}
        self._nav_icon_kinds: dict[str, str] = {}
        self._page_indices: dict[str, int] = {}
        for key, title, icon_kind in (
            ("reminders", "Напоминания", "timer"),
            ("chat", "Диалог с Ядром", "chat"),
            ("learning", "Обучение", "spark"),
            ("capture", "Окна и запись", "video"),
            ("tunnels", "Туннели", "globe"),
            ("settings", "Настройки", "settings"),
            ("diagnostics", "Диагностика", "activity"),
        ):
            btn = QPushButton(title, self.section_nav_bar)
            btn.setObjectName("NavBtn")
            btn.setIconSize(QSize(13, 13))
            btn.setIcon(make_icon(icon_kind, 13, "#9ab3ae"))
            btn.clicked.connect(lambda _c=False, k=key: self.select_page(k))
            snl.addWidget(btn)
            self._nav_buttons[key] = btn
            self._nav_icon_kinds[key] = icon_kind
        self.section_nav_bar.hide()
        root.addWidget(self.section_nav_bar)

        # 4. Full-width Body Container hosting QStackedWidget + Floating StageDrawer overlay
        self._body_container = QWidget(self)
        self._body_container.setObjectName("StageBody")
        body_lay = QVBoxLayout(self._body_container)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)
        self.stack = _CurrentPageStackedWidget(self._body_container)
        self.stack.setObjectName("StageStack")
        body_lay.addWidget(self.stack, 1)
        root.addWidget(self._body_container, 1)

        self._drawer_scrim = _DrawerScrim(self._body_container)
        self._drawer_shadow = self._drawer_scrim
        self._drawer_scrim.clicked.connect(lambda: self.set_drawer_open(False))
        self.drawer = StageDrawer(self._body_container)
        self.drawer.hide()
        self.sections_popover: SectionsPopover | None = None
        self._drawer_anim = QVariantAnimation(self)
        self._drawer_anim.setDuration(160)
        self._drawer_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._drawer_anim.valueChanged.connect(self._on_drawer_anim_value)
        self._body_container.installEventFilter(self)

        # Build Core Stage ("commands") + staged placeholders (replaced in production mode)
        self._build_commands_page()
        self._build_staged_page("chat", "Диалог с Ядром", "Раздел диалога с доказательным Ядром.")
        self._build_staged_page("learning", "Обучение", "Раздел личных фраз и обучения.")
        self._build_staged_page("reminders", "Напоминания", "Раздел напоминаний и таймера.")
        self._build_staged_page("capture", "Окна и запись", "Раздел окон и записи.")
        self._build_staged_page("tunnels", "Туннели", "Раздел управления Microsoft Dev Tunnels.")
        self._build_settings_r40_page()
        self._build_diagnostics_page()

        self.select_page("commands")

        # Wire header, capsule & drawer signals
        self.btn_to_compact.clicked.connect(self.to_compact_requested)
        self.btn_interrupt.clicked.connect(self.interrupt_requested)
        self.btn_voice.clicked.connect(self.toggle_voice_requested)
        self.btn_spoken_mode.clicked.connect(self.spoken_mode_cycle_requested)
        self.btn_stop_rec.clicked.connect(self.stop_recording_requested)
        self.btn_mode.clicked.connect(self.behavior_toggle_requested)
        self.btn_help.clicked.connect(self._on_help_btn_clicked)
        self.btn_drawer.clicked.connect(self._on_drawer_btn_clicked)
        self.btn_sections.clicked.connect(self._on_sections_btn_clicked)
        self.btn_settings.clicked.connect(lambda: self.select_page("settings"))
        self.drawer.close_requested.connect(lambda: self.set_drawer_open(False))
        self.drawer.command_requested.connect(self._on_drawer_command)
        self.drawer.open_reminders_requested.connect(self._on_drawer_open_reminders)
        self.drawer.open_learning_requested.connect(self._on_drawer_open_learning)
        self.drawer.history_insert_requested.connect(self._on_drawer_history_insert)
        self.ptt_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
        self.ptt_shortcut.setContext(Qt.WindowShortcut)
        self.ptt_shortcut.activated.connect(self.push_to_talk_requested)
        self._commands_page.installEventFilter(self)
        if self.feed_scroll.viewport() is not None:
            self.feed_scroll.viewport().installEventFilter(self)
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def set_animated(self, animated: bool) -> None:
        self._animated = bool(animated)

    def _apply_win11_dwm_frame(self) -> bool:
        if self._smoke_mode:
            return False
        try:
            hwnd = int(self.winId())
        except Exception:
            return False
        if hwnd > 0 and hwnd == self._dwm_applied_hwnd:
            return True
        ok = apply_win11_dwm_frame(self, smoke=self._smoke_mode)
        if ok and hwnd > 0:
            self._dwm_applied_hwnd = hwnd
        return ok

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_win11_dwm_frame()

    @property
    def current_page(self) -> str:
        return self._current_page

    @property
    def orb_slot(self) -> QWidget:
        """Active slot hosting the single shared Orb (stage_orb_slot on Core Stage, header_orb_slot elsewhere)."""
        return self.stage_orb_slot if self._current_page == "commands" else self.header_orb_slot

    def _is_low_height(self) -> bool:
        if (self.testAttribute(Qt.WA_Resized) or self.isMaximized()) and self.height() >= 620:
            return False
        return self._workarea.height() <= 600 or (
            self.testAttribute(Qt.WA_Resized) and 0 < self.height() <= 580
        )

    def _apply_height_adaptation(
        self,
        *,
        any_attention: bool | None = None,
        compact_orb_attention: bool | None = None,
    ) -> None:
        if any_attention is None:
            any_attention = self._any_attention_cached
        else:
            self._any_attention_cached = bool(any_attention)
        if compact_orb_attention is not None:
            self._compact_orb_for_attention = bool(compact_orb_attention)
        low = self._is_low_height()
        if low:
            stage_side = 168
        elif self._compact_orb_for_attention:
            stage_side = 206
        else:
            stage_side = 270
        if self.stage_orb_slot.width() != stage_side or self.stage_orb_slot.height() != stage_side:
            self.stage_orb_slot.setFixedSize(stage_side, stage_side)
        if self._mounted_orb is not None and self._mounted_orb.parent() is self.stage_orb_slot:
            if self._mounted_orb.width() != stage_side or self._mounted_orb.height() != stage_side:
                self._mounted_orb.set_side(stage_side)
        self._header_layout.setContentsMargins(12 if low else 14, 2 if low else 8, 12 if low else 14, 2 if low else 6)
        self.feed_layout.setContentsMargins(0, 0 if low else 2, 0, 0 if low else 2)
        self.feed_layout.setSpacing(2 if low else 4)
        self.feed_scroll.set_max_cap(
            104
            if (low and any_attention)
            else (128 if self._compact_orb_for_attention else (196 if low else 240))
        )
        self.attention_zone.set_max_cap(168 if low else 360)
        self.target_view.setMinimumHeight(38 if low else 44)
        self.target_view.setMaximumHeight(48 if low else 82)
        self._cmd_page_layout.setSpacing(3 if low else (4 if self._compact_orb_for_attention else 6))
        self._sync_cmd_page_margins()
        self._last_low_height = low

    def target_orb_size(self) -> int:
        if self._current_page == "commands":
            if self._is_low_height():
                return 168
            return 206 if self._compact_orb_for_attention else 270
        return 44

    def _on_orb_ticked(self, dt: float) -> None:
        if (
            not self._stage_neural_bg
            or self._current_page != "commands"
            or not self.isVisible()
            or self.isMinimized()
        ):
            return
        act = 0.0
        orb = self._mounted_orb
        m = getattr(orb, "motion", None) if orb is not None else None
        if m is not None:
            act = max(
                float(getattr(m, "skynetAmp", 0.0)),
                float(getattr(m, "thinkAmt", 0.0)),
                float(getattr(m, "userAmp", 0.0)) * 0.85,
            )
        self._neural_activity = max(0.0, min(1.0, act))
        speed = 0.42 + self._neural_activity * 1.45
        self._neural_phase = (self._neural_phase + max(0.0, float(dt)) * speed) % 10000.0
        self._neural_tick_count += 1
        self.update()

    def _collect_stage_readability_rects(self) -> list[QRectF]:
        """Collect visible Stage content card bounding boxes (+6 px pad) for neural Readability Mask."""
        rects: list[QRectF] = []
        candidates: list[QWidget | None] = [
            getattr(self, "hud_card_cpu", None),
            getattr(self, "hud_card_ram", None),
            getattr(self, "hud_card_gpu", None),
            getattr(self, "hud_card_vram", None),
            getattr(self, "stage_hud_compact_pill", None),
            getattr(self, "stage_timer_pill", None),
            getattr(self, "welcome_card", None),
            getattr(self, "attention_zone", None),
        ]
        if getattr(self, "feed_cards", None) and getattr(self, "feed_scroll", None) is not None and self.feed_scroll.isVisible():
            candidates.append(self.feed_cards[0])
        for w in candidates:
            if w is None or not w.isVisible() or w.width() <= 0 or w.height() <= 0:
                continue
            tl = w.mapTo(self, QPoint(0, 0))
            rects.append(QRectF(float(tl.x()), float(tl.y()), float(w.width()), float(w.height())).adjusted(-6.0, -6.0, 6.0, 6.0))
        return rects

    def _paint_salvation_neural_backdrop(self, p: QPainter, cx: float, cy: float, w: float, h: float) -> None:
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        is_ruby = self._orb_style == "salvation_ruby" and self._stage_aura not in ("confirm", "error")
        act = self._neural_activity

        if self.stage_orb_slot.isVisible() and self.stage_orb_slot.width() > 0:
            slot_tl = self.stage_orb_slot.mapTo(self, QPoint(0, 0))
            slot_w = float(self.stage_orb_slot.width())
            slot_h = float(self.stage_orb_slot.height())
            slot_left = float(slot_tl.x())
            slot_right = float(slot_tl.x() + slot_w)
            slot_top = float(slot_tl.y())
            slot_bottom = float(slot_tl.y() + slot_h)
        else:
            slot_w = 168.0 if self._is_low_height() else 270.0
            slot_h = slot_w
            half_s = slot_w * 0.5
            slot_left, slot_right = cx - half_s, cx + half_s
            slot_top, slot_bottom = cy - half_s, cy + half_s

        # 1. Delicate warm ruby core undertone behind the 3D Core (fades cleanly to 0 before slot border)
        if is_ruby:
            ruby_r = max(68.0, slot_w * 0.44)
            rhaze = QRadialGradient(cx, cy, ruby_r)
            rhaze.setColorAt(0.0, QColor(154, 28, 50, int(round(28 + act * 18))))
            rhaze.setColorAt(0.55, QColor(98, 18, 36, 10))
            rhaze.setColorAt(1.0, QColor(20, 8, 14, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(rhaze)
            p.drawEllipse(QPointF(cx, cy), ruby_r, ruby_r)

        # 2. Circular tier-0 roots at r_anchor = slot_w * 0.445 + outer organic mainframe web
        r_anchor = slot_w * 0.445
        left_inner = max(14.0, slot_left - 14.0)
        left_span = max(20.0, left_inner - 10.0)
        right_inner = min(w - 14.0, slot_right + 14.0)
        right_span = max(20.0, (w - 10.0) - right_inner)
        y_top = 48.0
        y_span = max(80.0, h - y_top - 16.0)
        phase = self._neural_phase

        pts: list[QPointF] = []
        root_exits: dict[int, QPointF] = {}
        for idx, (side, pa_val, pb_val, _hub, _hr, tier) in enumerate(_SALVATION_NEURAL_NODES):
            if tier == 0:
                ang = radians(pa_val)
                px = cx + cos(ang) * r_anchor
                py = cy + sin(ang) * r_anchor
                pts.append(QPointF(px, py))
                # Boundary-safe exit waypoint keeping stage_orb_slot perimeter delta <= 1:
                # diagonal roots (~±49/131/229 deg) exit through exact slot corner;
                # lateral roots (~±18/162/198 deg) cross slot_left/slot_right strictly horizontally.
                if abs(sin(ang)) > 0.62:
                    ex_x = (slot_left - 4.0) if side < 0 else (slot_right + 4.0)
                    ex_y = (slot_top - 4.0) if sin(ang) < 0.0 else (slot_bottom + 4.0)
                else:
                    ex_x = (slot_left - 6.0) if side < 0 else (slot_right + 6.0)
                    ex_y = float(round(py))
                    pts[-1] = QPointF(px, ex_y)
                root_exits[idx] = QPointF(ex_x, ex_y)
            else:
                if side < 0:
                    px = left_inner - pa_val * left_span
                else:
                    px = right_inner + pa_val * right_span
                py = y_top + pb_val * y_span
                # Subtle organic breathing (±1.65 px) on outer tiers
                px += sin(phase * 0.55 + idx * 1.37) * 1.65
                py += cos(phase * 0.47 + idx * 1.91) * 1.65
                pts.append(QPointF(px, py))

        read_rects = self._collect_stage_readability_rects()

        if self._stage_aura == "confirm":
            axon_rgb = (232, 174, 72)
            pulse_outer_rgb = (255, 212, 118)
        elif self._stage_aura == "error":
            axon_rgb = (224, 94, 102)
            pulse_outer_rgb = (255, 148, 152)
        else:
            axon_rgb = (86, 218, 206)
            pulse_outer_rgb = (144, 250, 236)
        pulse_inner_rgb = (255, 122, 146) if is_ruby else pulse_outer_rgb

        # 2A. Two ultra-delicate upper & lower inter-hemisphere orbital bridges outside r_anchor (alpha <= 15, no pulses)
        for bridge_y_edge, ctrl_y in (
            (slot_top - 4.0, max(48.0, slot_top - 22.0)),
            (slot_bottom + 4.0, min(h - 22.0, slot_bottom + 24.0)),
        ):
            b_start = QPointF(slot_left - 10.0, bridge_y_edge)
            b_ctrl = QPointF(cx, ctrl_y)
            b_end = QPointF(slot_right + 10.0, bridge_y_edge)
            b_box = QRectF(b_start.x(), min(bridge_y_edge, ctrl_y), b_end.x() - b_start.x(), abs(ctrl_y - bridge_y_edge) + 2.0)
            b_alpha = 9 if any(r.intersects(b_box) for r in read_rects) else 14
            bpen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], b_alpha), 0.9)
            bpen.setCapStyle(Qt.RoundCap)
            p.setPen(bpen)
            p.setBrush(Qt.NoBrush)
            bpath = QPainterPath(b_start)
            bpath.quadTo(b_ctrl, b_end)
            p.drawPath(bpath)

        # 2B. Outward axons + traveling pulses with Readability Mask
        for e_idx, (i, j, off, has_pulse) in enumerate(_SALVATION_NEURAL_EDGES):
            tier_i = _SALVATION_NEURAL_NODES[i][5]
            tier_j = _SALVATION_NEURAL_NODES[j][5]
            base_a = 33 if (tier_i == 0 and tier_j <= 1) else (27 if tier_i <= 1 else 22)
            alpha = min(37, max(21, int(round(base_a + act * 5))))
            p1, p2 = pts[i], pts[j]
            mid = root_exits.get(i)

            if mid is not None:
                segs = ((p1, mid), (mid, p2))
            else:
                segs = ((p1, p2),)

            intersects_card = any(
                _segment_intersects_rect(s_a, s_b, r) for s_a, s_b in segs for r in read_rects
            )
            draw_alpha = min(alpha, 9) if intersects_card else alpha
            pen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], draw_alpha), 0.95)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            if mid is not None:
                p.drawPolyline(QPolygonF([p1, mid, p2]))
            else:
                p.drawLine(p1, p2)

            if has_pulse:
                u = (phase * (0.28 + (e_idx % 4) * 0.06) + off) % 1.0
                env = sin(u * pi)
                if env > 0.08:
                    if mid is not None:
                        l1 = sqrt((mid.x() - p1.x()) ** 2 + (mid.y() - p1.y()) ** 2)
                        l2 = sqrt((p2.x() - mid.x()) ** 2 + (p2.y() - mid.y()) ** 2)
                        tot = max(1e-6, l1 + l2)
                        dist_u = u * tot
                        if dist_u <= l1:
                            t_seg = dist_u / max(1e-6, l1)
                            qx = p1.x() + (mid.x() - p1.x()) * t_seg
                            qy = p1.y() + (mid.y() - p1.y()) * t_seg
                        else:
                            t_seg = (dist_u - l1) / max(1e-6, l2)
                            qx = mid.x() + (p2.x() - mid.x()) * t_seg
                            qy = mid.y() + (p2.y() - mid.y()) * t_seg
                    else:
                        qx = p1.x() + (p2.x() - p1.x()) * u
                        qy = p1.y() + (p2.y() - p1.y()) * u

                    qpt = QPointF(qx, qy)
                    if not any(r.contains(qpt) for r in read_rects):
                        prgb = pulse_inner_rgb if (tier_i == 0 and is_ruby) else pulse_outer_rgb
                        prad = 1.4 + 0.7 * act
                        pa = int(round((72 + 108 * act) * env))
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(prgb[0], prgb[1], prgb[2], max(18, min(195, pa // 3))))
                        p.drawEllipse(qpt, prad * 2.1, prad * 2.1)
                        p.setBrush(QColor(prgb[0], prgb[1], prgb[2], max(32, min(225, pa))))
                        p.drawEllipse(qpt, prad, prad)

        # 3. Regular nodes & 4 asymmetric slowly rotating 7-vertex geodesic mini-hubs
        hub_idx = 0
        for idx, (_side, _pa, _pb, is_hub, hub_r, tier) in enumerate(_SALVATION_NEURAL_NODES):
            pt = pts[idx]
            in_card = any(r.contains(pt) for r in read_rects)
            if not is_hub:
                if in_card:
                    continue
                node_rgb = pulse_inner_rgb if (tier == 0 and is_ruby) else axon_rgb
                na = int(round((52 if tier == 0 else 40) + act * 26))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(node_rgb[0], node_rgb[1], node_rgb[2], min(135, na)))
                p.drawEllipse(pt, 1.8 if tier == 0 else 1.45, 1.8 if tier == 0 else 1.45)
                continue

            # Rotating 7-vertex geodesic cluster (1 center + 6 outer tilted vertices)
            ang0 = phase * (0.34 + 0.05 * (hub_idx % 3)) + hub_idx * 1.57
            hub_idx += 1
            ring_pts: list[QPointF] = []
            for k in range(6):
                a = ang0 + k * (pi / 3.0)
                rx = cos(a) * hub_r
                ry = sin(a) * hub_r * 0.82
                ring_pts.append(QPointF(pt.x() + rx, pt.y() + ry))

            dim_scale = 0.28 if in_card else 1.0
            hpen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], int(round((36 + act * 22) * dim_scale))), 0.85)
            p.setPen(hpen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(pt, hub_r * 1.18, hub_r * 1.18)

            gpen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], int(round((46 + act * 28) * dim_scale))), 0.85)
            p.setPen(gpen)
            for k in range(6):
                p.drawLine(ring_pts[k], ring_pts[(k + 1) % 6])
                p.drawLine(pt, ring_pts[k])
                if k < 3:
                    p.drawLine(ring_pts[k], ring_pts[(k + 2) % 6])

            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pulse_outer_rgb[0], pulse_outer_rgb[1], pulse_outer_rgb[2], int(round((92 + act * 55) * dim_scale))))
            for rp in ring_pts:
                p.drawEllipse(rp, 1.35, 1.35)
            c_rgb = pulse_inner_rgb if is_ruby else pulse_outer_rgb
            p.setBrush(QColor(c_rgb[0], c_rgb[1], c_rgb[2], int(round((135 + act * 65) * dim_scale))))
            p.drawEllipse(pt, 2.1, 2.1)

        p.restore()

    def _paint_hud_callout_lines(self, p: QPainter, cx: float, cy: float) -> None:
        if not (
            self._show_stage_hud
            and hasattr(self, "hud_wing_left")
            and self.hud_wing_left.isVisible()
            and self.hud_wing_right.isVisible()
            and self.stage_orb_slot.isVisible()
            and self.stage_orb_slot.width() > 0
        ):
            return
        slot_tl = self.stage_orb_slot.mapTo(self, QPoint(0, 0))
        slot_w = float(self.stage_orb_slot.width())
        slot_left = float(slot_tl.x())
        slot_right = float(slot_tl.x() + slot_w)
        ring_r = slot_w * 0.415
        anchor_r = min(slot_w * 0.455, ring_r + 8.0)

        if self._stage_aura == "confirm":
            line_rgb = (245, 185, 76)
            dot_rgb = (255, 218, 126)
        elif self._stage_aura == "error":
            line_rgb = (238, 102, 108)
            dot_rgb = (255, 162, 166)
        else:
            line_rgb = (92, 224, 210)
            dot_rgb = (255, 132, 152) if self._orb_style == "salvation_ruby" else (144, 250, 236)

        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        line_pen = QPen(QColor(line_rgb[0], line_rgb[1], line_rgb[2], 84), 1.0)
        line_pen.setCapStyle(Qt.RoundCap)
        line_pen.setJoinStyle(Qt.RoundJoin)

        cards = (
            (self.hud_card_cpu, -1, -1),
            (self.hud_card_ram, -1, 1),
            (self.hud_card_gpu, 1, -1),
            (self.hud_card_vram, 1, 1),
        )
        for card, side, v_sign in cards:
            if not card.isVisible() or card.width() <= 0 or card.height() <= 0:
                continue
            c_tl = card.mapTo(self, QPoint(0, 0))
            c_cy = float(c_tl.y()) + float(card.height()) * 0.5
            y_end = float(round(cy + v_sign * (anchor_r * 0.375)))
            dx_ring = sqrt(max(1.0, anchor_r * anchor_r - (y_end - cy) ** 2))
            if side < 0:
                x_start = float(c_tl.x() + card.width()) + 1.0
                x_stub = x_start + 4.0
                x_knee = min(slot_left - 6.0, x_start + max(6.0, (slot_left - x_start) * 0.62))
                x_end = cx - dx_ring
            else:
                x_start = float(c_tl.x()) - 1.0
                x_stub = x_start - 4.0
                x_knee = max(slot_right + 6.0, x_start - max(6.0, (x_start - slot_right) * 0.62))
                x_end = cx + dx_ring

            poly = QPolygonF([
                QPointF(x_start, c_cy),
                QPointF(x_stub, c_cy),
                QPointF(x_knee, y_end),
                QPointF(x_end, y_end),
            ])
            p.setPen(line_pen)
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(poly)

            # Card edge socket dot
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(line_rgb[0], line_rgb[1], line_rgb[2], 140))
            p.drawEllipse(QPointF(x_start, c_cy), 1.6, 1.6)

            # Glowing ring anchor dot (well inside slot, never on slot border)
            p.setBrush(QColor(dot_rgb[0], dot_rgb[1], dot_rgb[2], 54))
            p.drawEllipse(QPointF(x_end, y_end), 4.2, 4.2)
            p.setBrush(QColor(dot_rgb[0], dot_rgb[1], dot_rgb[2], 205))
            p.drawEllipse(QPointF(x_end, y_end), 1.9, 1.9)

        p.restore()

    def paintEvent(self, event) -> None:
        w, h = float(self.width()), float(self.height())
        if w <= 0.0 or h <= 0.0:
            return
        with QPainter(self) as p:
            if self._current_page != "commands":
                p.fillRect(self.rect(), QColor("#091019"))
                return
            if self.stage_orb_slot.isVisible() and self.stage_orb_slot.width() > 0:
                center_pt = self.stage_orb_slot.mapTo(self, self.stage_orb_slot.rect().center())
                cur_center = (int(center_pt.x()), int(center_pt.y()))
                if self._last_orb_center is not None and (
                    abs(cur_center[0] - self._last_orb_center[0]) >= 1
                    or abs(cur_center[1] - self._last_orb_center[1]) >= 1
                ):
                    self._last_orb_center = cur_center
                    if event.rect() != self.rect():
                        self.update(self.rect())
                else:
                    self._last_orb_center = cur_center
                cx, cy = float(center_pt.x()), float(center_pt.y())
            else:
                cx, cy = w * 0.5, h * 0.36
            radius = max(1.0, 0.68 * max(w, h))
            if self._stage_neural_bg:
                center_col = {
                    "confirm": QColor(42, 31, 16),
                    "error": QColor(44, 18, 24),
                    "active": QColor(16, 49, 58),
                }.get(self._stage_aura, QColor(13, 36, 44))
            else:
                center_col = {
                    "confirm": QColor(36, 27, 14),
                    "error": QColor(38, 16, 22),
                    "active": QColor(14, 42, 50),
                }.get(self._stage_aura, QColor(11, 29, 36))
            grad = QRadialGradient(cx, cy, radius)
            grad.setColorAt(0.0, center_col)
            grad.setColorAt(0.62, QColor(8, 13, 20))
            grad.setColorAt(1.0, QColor(5, 8, 13))
            p.fillRect(self.rect(), grad)
            if self._stage_neural_bg:
                self._paint_salvation_neural_backdrop(p, cx, cy, w, h)
            self._paint_hud_callout_lines(p, cx, cy)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if (
            self._initial_workarea_applied
            and not self._in_workarea_apply
            and not self.isMaximized()
            and not self.isFullScreen()
            and not self.isMinimized()
        ):
            self._user_resized_custom = self.size() != self._default_workarea_size
        self._apply_height_adaptation()
        self._drawer_anim.stop()
        self._position_drawer()
        self._reposition_sections_popover()
        self._sync_stage_hud_layout()
        if self._current_page == "commands":
            self._cmd_page_layout.activate()
            self._sync_spotlight_feed_geometry()
            self._sync_orb_center_repaint()
            self.update()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self._apply_height_adaptation()
            self._drawer_anim.stop()
            self._position_drawer()
            self._reposition_sections_popover()
            self._sync_stage_hud_layout()
            if self._current_page == "commands":
                self._cmd_page_layout.activate()
                self._sync_spotlight_feed_geometry()
                self._sync_orb_center_repaint()
            self.update()

    def _on_drawer_btn_clicked(self, checked: bool) -> None:
        if checked:
            self.open_drawer_mode("history")
        else:
            self.set_drawer_open(False)

    def _on_help_btn_clicked(self, checked: bool) -> None:
        if checked:
            self.open_drawer_mode("help")
        else:
            self.set_drawer_open(False)

    def open_drawer_mode(self, mode: str, *, reset_search: bool = False) -> None:
        want = "help" if mode == "help" else "history"
        if reset_search and want == "help":
            self.drawer.help_search_edit.clear()
        self.drawer.set_mode(want)
        self.set_drawer_open(True)

    def _on_decision_pill_clicked(self) -> None:
        if self.drawer.isVisible():
            self.set_drawer_open(False)
        if self._current_page != "commands":
            self.select_page("commands")

    def build_sections_menu(self) -> QMenu:
        """Build a quick dark-glass jump menu across the 6 working sections (settings has its own gear button)."""
        menu = QMenu(self)
        for key, _icon, title, _sub in SectionsPopover.ITEMS:
            act = menu.addAction(title)
            act.setCheckable(True)
            act.setChecked(self._current_page == key)
            act.triggered.connect(lambda _c=False, k=key: self.select_page(k))
        return style_dark_menu(menu)

    def _sync_header_nav_highlights(self) -> None:
        key = self._current_page
        is_stage = key == "commands"
        popover_open = self.sections_popover is not None and self.sections_popover.isVisible()
        self.btn_sections.setProperty("active", ((not is_stage) and (key != "settings")) or popover_open)
        self.btn_sections.style().unpolish(self.btn_sections)
        self.btn_sections.style().polish(self.btn_sections)
        self.btn_settings.setProperty("active", key == "settings")
        self.btn_settings.style().unpolish(self.btn_settings)
        self.btn_settings.style().polish(self.btn_settings)

    def _reposition_sections_popover(self, *, force: bool = False) -> None:
        pop = self.sections_popover
        if pop is None or (not force and not pop.isVisible()):
            return
        pop.set_anchor_global_rect(QRect(self.btn_sections.mapToGlobal(QPoint(0, 0)), self.btn_sections.size()))
        pop.adjustSize()
        pw = max(360, pop.sizeHint().width())
        ph = max(220, pop.sizeHint().height())
        pop.resize(pw, ph)

        btn_br = self.btn_sections.mapToGlobal(QPoint(self.btn_sections.width(), self.btn_sections.height() + 6))
        win_tl = self.mapToGlobal(QPoint(0, 0))
        win_br = self.mapToGlobal(QPoint(self.width(), self.height()))
        x = btn_br.x() - pw
        y = btn_br.y()

        # Clamp within window right/left bounds; clamp to screen only when screen is at least as wide as window
        x = min(x, win_br.x() - pw - 10)
        x = max(x, win_tl.x() + 10)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if avail.width() >= max(pw + 24, self.width() - 40) and avail.height() >= max(ph + 24, self.height() - 40):
                x = max(avail.left() + 8, min(x, avail.right() - pw - 8))
                if y + ph > avail.bottom() - 8:
                    y = max(avail.top() + 8, btn_br.y() - self.btn_sections.height() - ph - 12)
        pop.move(x, y)

    def open_sections_popover(self) -> SectionsPopover:
        """Open the floating rounded 2x3 SectionsPopover right-aligned under btn_sections."""
        if self.sections_popover is None:
            self.sections_popover = SectionsPopover(self, current_page=self._current_page)
            self.sections_popover.section_selected.connect(self.select_page)
            self.sections_popover.closed.connect(self._sync_header_nav_highlights)
        else:
            self.sections_popover.set_current_page(self._current_page)
        pop = self.sections_popover
        self._reposition_sections_popover(force=True)
        pop.show()
        pop.raise_()
        self._sync_header_nav_highlights()
        return pop

    def _on_sections_btn_clicked(self) -> None:
        pop = self.sections_popover
        if pop is not None:
            if pop.isVisible():
                pop.hide()
                pop._last_external_hide_mono = 0.0
                return
            if pop._last_external_hide_mono > 0.0 and (time.monotonic() - pop._last_external_hide_mono) < 0.20:
                pop._last_external_hide_mono = 0.0
                return
        self.open_sections_popover()

    def _on_drawer_command(self, cmd: str) -> None:
        clean = str(cmd or "").strip()
        if clean:
            self.submit_requested.emit(clean, self.card_id)

    def _on_drawer_open_reminders(self) -> None:
        self.set_drawer_open(False)
        self.select_page("reminders")

    def _on_drawer_open_learning(self) -> None:
        self.set_drawer_open(False)
        self.select_page("learning")

    def _on_drawer_history_insert(self, cmd: str) -> None:
        clean = str(cmd or "").strip()
        if not clean:
            return
        self.set_drawer_open(False)
        if self._current_page != "commands":
            self.select_page("commands")
        self.cmd_input.setText(clean)
        self.draft_changed.emit(clean)
        self.cmd_input.setFocus()
        self.cmd_input.end(False)

    def _on_timer_pill_clicked(self) -> None:
        if self.drawer.isVisible() and self.drawer.mode == "history":
            self.set_drawer_open(False)
            self.select_page("reminders")
        else:
            self.open_drawer_mode("history")

    def toggle_drawer(self) -> None:
        if self.drawer.isVisible() and self.drawer.mode == "history":
            self.set_drawer_open(False)
        else:
            self.open_drawer_mode("history")

    DRAWER_MARGIN_TOP = 10
    DRAWER_MARGIN_RIGHT = 12
    DRAWER_MARGIN_BOTTOM = 12

    def _drawer_geometry(self, bw: int, bh: int) -> tuple[int, int, int, int]:
        dw = self._drawer_width()
        dh = max(220, bh - (self.DRAWER_MARGIN_TOP + self.DRAWER_MARGIN_BOTTOM))
        target_x = max(self.DRAWER_MARGIN_RIGHT, bw - dw - self.DRAWER_MARGIN_RIGHT)
        target_y = self.DRAWER_MARGIN_TOP
        return target_x, target_y, dw, dh

    def _apply_drawer_frame_x(self, x: int, bw: int, bh: int) -> None:
        target_x, target_y, dw, dh = self._drawer_geometry(bw, bh)
        start_x = bw + 8
        span = max(1.0, float(start_x - target_x))
        progress = max(0.0, min(1.0, float(start_x - x) / span))
        scrim_w = min(bw, dw + _DrawerScrim.EXTRA_VEIL_W)
        scrim_x = max(0, bw - scrim_w)
        self._drawer_scrim.setGeometry(scrim_x, 0, scrim_w, bh)
        self._drawer_scrim.set_drawer_rect(
            QRectF(float(x - scrim_x), float(target_y), float(dw), float(dh)),
            opacity=progress,
        )
        self.drawer.setGeometry(x, target_y, dw, dh)
        self._drawer_scrim.raise_()
        self.drawer.raise_()

    def _on_drawer_anim_value(self, value) -> None:
        if not self.drawer.isVisible():
            return
        bw = self._body_container.width()
        bh = self._body_container.height()
        if bw <= 0 or bh <= 0:
            return
        self._apply_drawer_frame_x(int(round(float(value))), bw, bh)

    def set_drawer_open(self, opened: bool) -> None:
        want = bool(opened)
        was_open = self.drawer.isVisible()
        mode = self.drawer.mode if want else ""
        for btn, should_check in ((self.btn_drawer, mode == "history"), (self.btn_help, mode == "help")):
            if btn.isChecked() != should_check:
                btn.blockSignals(True)
                try:
                    btn.setChecked(should_check)
                finally:
                    btn.blockSignals(False)
        self._drawer_anim.stop()
        if want:
            bw = self._body_container.width()
            bh = self._body_container.height()
            if self._animated and (not was_open) and bw > 0 and bh > 0:
                target_x, _ty, _dw, _dh = self._drawer_geometry(bw, bh)
                start_x = bw + 8
                self._apply_drawer_frame_x(start_x, bw, bh)
                self._drawer_scrim.show()
                self._drawer_scrim.raise_()
                self.drawer.show()
                self.drawer.raise_()
                if self.drawer.layout() is not None:
                    self.drawer.layout().activate()
                self._drawer_anim.setStartValue(float(start_x))
                self._drawer_anim.setEndValue(float(target_x))
                self._drawer_anim.start()
            else:
                self._position_drawer()
                self._drawer_scrim.show()
                self._drawer_scrim.raise_()
                self.drawer.show()
                self.drawer.raise_()
                if self.drawer.layout() is not None:
                    self.drawer.layout().activate()
        else:
            self.drawer.hide()
            self._drawer_scrim.hide()
        self._sync_cmd_page_margins()
        self._sync_stage_hud_layout()
        self.update()

    def _drawer_width(self) -> int:
        bw = self._body_container.width()
        return min(352, max(292, bw - 32)) if bw > 0 else 352

    def _sync_cmd_page_margins(self) -> None:
        low = self._is_low_height()
        right_pad = 14
        bot_pad = 4 if low else (8 if self._compact_orb_for_attention else 14)
        self._cmd_page_layout.setContentsMargins(14, 0 if low else 4, right_pad, bot_pad)

    def _position_drawer(self) -> None:
        bw = self._body_container.width()
        bh = self._body_container.height()
        if bw <= 0 or bh <= 0:
            return
        target_x, _ty, _dw, _dh = self._drawer_geometry(bw, bh)
        self._apply_drawer_frame_x(target_x, bw, bh)
        if self.drawer.isVisible():
            self._drawer_scrim.show()
            self._drawer_scrim.raise_()
            self.drawer.raise_()
        else:
            self._drawer_scrim.hide()
        self._sync_cmd_page_margins()
        if self._current_page == "commands":
            self.update()

    def _sync_orb_center_repaint(self) -> None:
        if self._current_page != "commands" or not hasattr(self, "stage_orb_slot"):
            return
        if not self.stage_orb_slot.isVisible() or self.stage_orb_slot.width() <= 0:
            return
        center_pt = self.stage_orb_slot.mapTo(self, self.stage_orb_slot.rect().center())
        cur = (int(center_pt.x()), int(center_pt.y()))
        prev = self._last_orb_center
        if prev is None or abs(cur[0] - prev[0]) >= 1 or abs(cur[1] - prev[1]) >= 1:
            self._last_orb_center = cur
            self.update(self.rect())

    def _point_in_widget(self, win_pt: QPoint, widget: QWidget | None) -> bool:
        if widget is None or not widget.isVisible():
            return False
        tl = widget.mapTo(self, QPoint(0, 0))
        return QRect(tl, widget.size()).contains(win_pt)

    def _maybe_close_drawer_on_outside_click(self, win_pt: QPoint, clicked_child: QWidget | None) -> None:
        if not self.drawer.isVisible():
            return
        for guard in (self.drawer, self.btn_drawer, self.btn_help, self.stage_timer_pill):
            if self._point_in_widget(win_pt, guard):
                return
        # Never treat clicks on interactive controls, header buttons, or cards as "free Stage area"
        w = clicked_child
        while w is not None and w is not self:
            if isinstance(w, (QAbstractButton, QLineEdit, QPlainTextEdit, StageDrawer)):
                return
            if w.objectName() in (
                "DeskHeader",
                "StageHudCard",
                "WelcomeCard",
                "StageInputCapsule",
                "DecisionCard",
                "ClarifyCard",
                "SuggestionBar",
                "TeachBar",
            ):
                return
            w = w.parentWidget()
        self.set_drawer_open(False)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.drawer.isVisible():
            pt = event.position().toPoint()
            self._maybe_close_drawer_on_outside_click(pt, self.childAt(pt))
        super().mousePressEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if watched is self._body_container and event.type() == QEvent.Resize:
            self._drawer_anim.stop()
            self._position_drawer()
        elif watched in (getattr(self, "_commands_page", None), getattr(self, "feed_scroll", None).viewport() if hasattr(self, "feed_scroll") else None) and event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton and self.drawer.isVisible():
                local_pt = event.position().toPoint()
                win_pt = watched.mapTo(self, local_pt)
                self._maybe_close_drawer_on_outside_click(win_pt, watched.childAt(local_pt))
        elif hasattr(self, "stage_orb_slot") and watched is self.stage_orb_slot and event.type() in (
            QEvent.Move,
            QEvent.Resize,
            QEvent.Show,
        ):
            self._sync_orb_center_repaint()
        elif watched is getattr(self, "cmd_input", None) and event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            focused = event.type() == QEvent.FocusIn
            if self.inp_panel.property("focused") != focused:
                self.inp_panel.setProperty("focused", focused)
                self.inp_panel.style().unpolish(self.inp_panel)
                self.inp_panel.style().polish(self.inp_panel)
        return super().eventFilter(watched, event)

    def _centered_row(self, widget: QWidget, *, max_width: int = 620) -> QHBoxLayout:
        widget.setMaximumWidth(max_width)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addStretch(1)
        row.addWidget(widget, 1000)
        row.addStretch(1)
        return row

    def _build_commands_page(self) -> None:
        page = QWidget(self.stack)
        page.setObjectName("StagePage")
        self._commands_page = page
        pl = QVBoxLayout(page)
        pl.setContentsMargins(14, 4, 14, 14)
        pl.setSpacing(6)
        self._cmd_page_layout = pl

        # Hidden compatibility counter
        self.journal_count = QLabel("Записей: 0", page)
        self.journal_count.hide()

        # Elastic top air spacer centering the 3D Core on the Stage
        pl.addStretch(2)

        # A. Center Hero Row: [Left 2x1 Cards 208px] -- 20px -- [3D Core Orb 270/168] -- 20px -- [Right 2x1 Cards 208px]
        self.stage_hero_row = QHBoxLayout()
        self.stage_hero_row.setContentsMargins(0, 0, 0, 0)
        self.stage_hero_row.setSpacing(20)
        self.stage_hero_row.addStretch(1)

        def _make_hud_card(parent_col: QWidget) -> tuple[QFrame, QVBoxLayout]:
            card = QFrame(parent_col)
            card.setObjectName("StageHudCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(5)
            return card, cl

        # Left Telemetry Column (2 separate cards: CPU & ОЗУ) — strictly fixed 208px
        self.hud_wing_left = QWidget(page)
        self.hud_wing_left.setObjectName("StageHudWing")
        self.hud_wing_left.setFixedWidth(208)
        hl_left = QVBoxLayout(self.hud_wing_left)
        hl_left.setContentsMargins(0, 0, 0, 0)
        hl_left.setSpacing(13)

        # Card 1: CPU (top-left)
        self.hud_card_cpu, cpu_lay = _make_hud_card(self.hud_wing_left)
        cpu_head = QHBoxLayout()
        cpu_head.setContentsMargins(0, 0, 0, 0)
        cpu_head.setSpacing(4)
        self.hud_cpu_cap = QLabel("CPU · ПРОЦЕССОР", self.hud_card_cpu)
        self.hud_cpu_cap.setObjectName("StageHudCap")
        self.hud_cpu_ai_badge = QLabel("ИИ 0.0%", self.hud_card_cpu)
        self.hud_cpu_ai_badge.setObjectName("StageHudAiTag")
        cpu_head.addWidget(self.hud_cpu_cap, 0, Qt.AlignVCenter)
        cpu_head.addStretch(1)
        cpu_head.addWidget(self.hud_cpu_ai_badge, 0, Qt.AlignVCenter)
        cpu_lay.addLayout(cpu_head)

        cpu_main = QHBoxLayout()
        cpu_main.setContentsMargins(0, 0, 0, 0)
        cpu_main.setSpacing(4)
        self.hud_cpu_value = QLabel("0%", self.hud_card_cpu)
        self.hud_cpu_value.setObjectName("StageHudValue")
        self.hud_cpu_ghz = QLabel("", self.hud_card_cpu)
        self.hud_cpu_ghz.setObjectName("StageHudSub")
        cpu_main.addWidget(self.hud_cpu_value, 0, Qt.AlignBaseline)
        cpu_main.addStretch(1)
        cpu_main.addWidget(self.hud_cpu_ghz, 0, Qt.AlignBaseline)
        cpu_lay.addLayout(cpu_main)

        self.hud_cpu_bar = QProgressBar(self.hud_card_cpu)
        self.hud_cpu_bar.setObjectName("StageHudBar")
        self.hud_cpu_bar.setRange(0, 100)
        self.hud_cpu_bar.setValue(0)
        self.hud_cpu_bar.setTextVisible(False)
        cpu_lay.addWidget(self.hud_cpu_bar)
        hl_left.addWidget(self.hud_card_cpu)

        # Card 2: ОЗУ (bottom-left)
        self.hud_card_ram, ram_lay = _make_hud_card(self.hud_wing_left)
        ram_head = QHBoxLayout()
        ram_head.setContentsMargins(0, 0, 0, 0)
        ram_head.setSpacing(4)
        self.hud_ram_cap = QLabel("ОЗУ", self.hud_card_ram)
        self.hud_ram_cap.setObjectName("StageHudCap")
        self.hud_ram_ai_badge = QLabel("ИИ 0 МБ", self.hud_card_ram)
        self.hud_ram_ai_badge.setObjectName("StageHudAiTag")
        ram_head.addWidget(self.hud_ram_cap, 0, Qt.AlignVCenter)
        ram_head.addStretch(1)
        ram_head.addWidget(self.hud_ram_ai_badge, 0, Qt.AlignVCenter)
        ram_lay.addLayout(ram_head)

        ram_main = QHBoxLayout()
        ram_main.setContentsMargins(0, 0, 0, 0)
        ram_main.setSpacing(4)
        self.hud_ram_value = QLabel("0 МБ", self.hud_card_ram)
        self.hud_ram_value.setObjectName("StageHudValue")
        self.hud_ram_sub = QLabel("Ядро + ИИ", self.hud_card_ram)
        self.hud_ram_sub.setObjectName("StageHudSub")
        ram_main.addWidget(self.hud_ram_value, 0, Qt.AlignBaseline)
        ram_main.addStretch(1)
        ram_main.addWidget(self.hud_ram_sub, 0, Qt.AlignBaseline)
        ram_lay.addLayout(ram_main)

        self.hud_ram_bar = QProgressBar(self.hud_card_ram)
        self.hud_ram_bar.setObjectName("StageHudBar")
        self.hud_ram_bar.setProperty("barTone", "ram")
        self.hud_ram_bar.setRange(0, 1000)
        self.hud_ram_bar.setValue(0)
        self.hud_ram_bar.setTextVisible(False)
        ram_lay.addWidget(self.hud_ram_bar)
        hl_left.addWidget(self.hud_card_ram)

        self.stage_hero_row.addWidget(self.hud_wing_left, 0, Qt.AlignVCenter)

        self.stage_orb_slot = QWidget(page)
        self.stage_orb_slot.setFixedSize(270, 270)
        self.stage_orb_slot.installEventFilter(self)
        self.stage_orb_slot_layout = QHBoxLayout(self.stage_orb_slot)
        self.stage_orb_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.stage_orb_slot_layout.setAlignment(Qt.AlignCenter)
        self.stage_hero_row.addWidget(self.stage_orb_slot, 0, Qt.AlignVCenter)

        # Right Telemetry Column (2 separate cards: GPU & VRAM) — strictly identical fixed 208px
        self.hud_wing_right = QWidget(page)
        self.hud_wing_right.setObjectName("StageHudWing")
        self.hud_wing_right.setFixedWidth(208)
        hl_right = QVBoxLayout(self.hud_wing_right)
        hl_right.setContentsMargins(0, 0, 0, 0)
        hl_right.setSpacing(13)

        # Card 3: GPU (top-right)
        self.hud_card_gpu, gpu_lay = _make_hud_card(self.hud_wing_right)
        gpu_head = QHBoxLayout()
        gpu_head.setContentsMargins(0, 0, 0, 0)
        gpu_head.setSpacing(4)
        self.hud_gpu_cap = QLabel("GPU", self.hud_card_gpu)
        self.hud_gpu_cap.setObjectName("StageHudCap")
        self.hud_gpu_temp = QLabel("—", self.hud_card_gpu)
        self.hud_gpu_temp.setObjectName("StageHudTemp")
        self.hud_gpu_temp.setProperty("tempTone", "normal")
        gpu_head.addWidget(self.hud_gpu_cap, 0, Qt.AlignVCenter)
        gpu_head.addStretch(1)
        gpu_head.addWidget(self.hud_gpu_temp, 0, Qt.AlignVCenter)
        gpu_lay.addLayout(gpu_head)

        gpu_main = QHBoxLayout()
        gpu_main.setContentsMargins(0, 0, 0, 0)
        gpu_main.setSpacing(4)
        self.hud_gpu_value = QLabel("0%", self.hud_card_gpu)
        self.hud_gpu_value.setObjectName("StageHudValue")
        self.hud_gpu_name = QLabel("GPU", self.hud_card_gpu)
        self.hud_gpu_name.setObjectName("StageHudSub")
        gpu_main.addWidget(self.hud_gpu_value, 0, Qt.AlignBaseline)
        gpu_main.addStretch(1)
        gpu_main.addWidget(self.hud_gpu_name, 0, Qt.AlignBaseline)
        gpu_lay.addLayout(gpu_main)

        self.hud_gpu_bar = QProgressBar(self.hud_card_gpu)
        self.hud_gpu_bar.setObjectName("StageHudBar")
        self.hud_gpu_bar.setProperty("barTone", "gpu")
        self.hud_gpu_bar.setRange(0, 100)
        self.hud_gpu_bar.setValue(0)
        self.hud_gpu_bar.setTextVisible(False)
        gpu_lay.addWidget(self.hud_gpu_bar)
        hl_right.addWidget(self.hud_card_gpu)

        # Card 4: VRAM (bottom-right)
        self.hud_card_vram, vram_lay = _make_hud_card(self.hud_wing_right)
        vram_head = QHBoxLayout()
        vram_head.setContentsMargins(0, 0, 0, 0)
        vram_head.setSpacing(4)
        self.hud_vram_cap = QLabel("VRAM", self.hud_card_vram)
        self.hud_vram_cap.setObjectName("StageHudCap")
        self.hud_gpu_badge = QLabel("ИИ 0 МБ · ПАРК", self.hud_card_vram)
        self.hud_gpu_badge.setObjectName("StageHudBadge")
        self.hud_gpu_badge.setProperty("gpuTone", "parked")
        vram_head.addWidget(self.hud_vram_cap, 0, Qt.AlignVCenter)
        vram_head.addStretch(1)
        vram_head.addWidget(self.hud_gpu_badge, 0, Qt.AlignVCenter)
        vram_lay.addLayout(vram_head)

        vram_main = QHBoxLayout()
        vram_main.setContentsMargins(0, 0, 0, 0)
        vram_main.setSpacing(4)
        self.hud_vram_value = QLabel("0 МБ", self.hud_card_vram)
        self.hud_vram_value.setObjectName("StageHudValue")
        self.hud_vram_sub = QLabel("ИИ VRAM", self.hud_card_vram)
        self.hud_vram_sub.setObjectName("StageHudSub")
        vram_main.addWidget(self.hud_vram_value, 0, Qt.AlignBaseline)
        vram_main.addStretch(1)
        vram_main.addWidget(self.hud_vram_sub, 0, Qt.AlignBaseline)
        vram_lay.addLayout(vram_main)

        self.hud_vram_bar = QProgressBar(self.hud_card_vram)
        self.hud_vram_bar.setObjectName("StageHudBar")
        self.hud_vram_bar.setProperty("barTone", "vram")
        self.hud_vram_bar.setRange(0, 100)
        self.hud_vram_bar.setValue(0)
        self.hud_vram_bar.setTextVisible(False)
        vram_lay.addWidget(self.hud_vram_bar)
        hl_right.addWidget(self.hud_card_vram)

        # Compatibility metadata mirrors (updated on every telemetry tick; tooltip shows stack/TTFA cleanly)
        self.hud_stack_label = QLabel("Zero-Vosk · FP16", self.hud_wing_right)
        self.hud_stack_label.setObjectName("StageHudSub")
        self.hud_stack_label.hide()
        self.hud_ttfa_value = QLabel("Готов", self.hud_wing_right)
        self.hud_ttfa_value.setObjectName("StageHudSub")
        self.hud_ttfa_value.hide()
        self.hud_tunnel_label = QLabel("", self.hud_wing_right)
        self.hud_tunnel_label.setObjectName("StageHudSub")
        self.hud_tunnel_label.hide()

        self.stage_hero_row.addWidget(self.hud_wing_right, 0, Qt.AlignVCenter)

        self.stage_hero_row.addStretch(1)
        pl.addLayout(self.stage_hero_row)

        # Compact single-line HUD pill shown automatically when available stage width < 760 px or low height
        self.stage_hud_compact_pill = QLabel("CPU 0% · ОЗУ 0 МБ · VRAM 0 МБ [Парковка]", page)
        self.stage_hud_compact_pill.setObjectName("StageHudCompactPill")
        self.stage_hud_compact_pill.setAlignment(Qt.AlignCenter)
        self.stage_hud_compact_pill.hide()
        pl.addWidget(self.stage_hud_compact_pill, 0, Qt.AlignHCenter)

        # Live active timer pill right beneath the Orb (vector timer icon + 04:58; hidden when inactive)
        self.stage_timer_pill = QPushButton("", page)
        self.stage_timer_pill.setObjectName("StageTimerPill")
        self.stage_timer_pill.setIcon(make_icon("timer", 14, "#9af8e8"))
        self.stage_timer_pill.setIconSize(QSize(14, 14))
        self.stage_timer_pill.setToolTip("Активный таймер — нажмите, чтобы открыть панель таймера")
        self.stage_timer_pill.clicked.connect(self._on_timer_pill_clicked)
        self.stage_timer_pill.hide()
        pl.addWidget(self.stage_timer_pill, 0, Qt.AlignHCenter)

        # Delicate live voice subtitle (hidden in calm idle; shown only for meaningful active states)
        self.voice_sub = QLabel("", page)
        self.voice_sub.setObjectName("StageSubtitle")
        self.voice_sub.setAlignment(Qt.AlignCenter)
        self.voice_sub.hide()
        pl.addWidget(self.voice_sub, 0, Qt.AlignHCenter)

        # B. Compact Centered Spotlight Zone (stretch=0, max-width 620 px — ONLY newest reply or welcome!)
        self.feed_scroll = _SpotlightScrollArea(page)
        self.feed_scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.command_feed = QWidget(self.feed_scroll)
        self.command_feed.setStyleSheet("background: transparent;")
        self.feed_host = self.command_feed
        self.feed_layout = QVBoxLayout(self.command_feed)
        self.feed_layout.setContentsMargins(0, 2, 0, 2)
        self.feed_layout.setSpacing(4)
        self.feed_scroll.setWidget(self.command_feed)

        # Airy Centered Welcome Card (shown when journal is empty, max-width 520 px, zero emoji!)
        self.welcome_card = QFrame(self.command_feed)
        self.welcome_card.setObjectName("WelcomeCard")
        self.welcome_card.setMaximumWidth(520)
        wl = QVBoxLayout(self.welcome_card)
        wl.setContentsMargins(16, 12, 16, 12)
        wl.setSpacing(8)
        w_title = QLabel("SkynetVS готов к работе", self.welcome_card)
        w_title.setAlignment(Qt.AlignCenter)
        w_title.setStyleSheet("font-size: 14px; font-weight: 600; color: #eff8f6;")
        w_hint = QLabel(
            "Скажите команду голосом, напишите ниже или выберите пример:",
            self.welcome_card,
        )
        w_hint.setObjectName("MutedNote")
        w_hint.setAlignment(Qt.AlignCenter)
        w_hint.setWordWrap(True)
        wl.addWidget(w_title)
        wl.addWidget(w_hint)

        ex_grid = QGridLayout()
        ex_grid.setContentsMargins(0, 2, 0, 0)
        ex_grid.setSpacing(8)
        examples = (
            ("Привет", "привет"),
            ("Включи музыку", "включи музыку"),
            ("Таймер на 5 минут", "поставь таймер на 5 минут"),
            ("Какая погода", "какая погода"),
        )
        for idx, (label, cmd) in enumerate(examples):
            chip = QPushButton(label, self.welcome_card)
            chip.setObjectName("ExampleChip")
            chip.clicked.connect(lambda _c=False, c=cmd: self.submit_requested.emit(c, self.card_id))
            ex_grid.addWidget(chip, idx // 2, idx % 2)
            self.example_buttons.append(chip)
        wl.addLayout(ex_grid)
        self.btn_welcome_help = QPushButton("Что я умею", self.welcome_card)
        self.btn_welcome_help.setObjectName("HelpChipBtn")
        self.btn_welcome_help.setIcon(make_icon("help", 13, "#9fe8dc"))
        self.btn_welcome_help.setIconSize(QSize(13, 13))
        self.btn_welcome_help.clicked.connect(lambda: self.open_drawer_mode("help"))
        wl.addWidget(self.btn_welcome_help, 0, Qt.AlignHCenter)
        self.feed_layout.addLayout(self._centered_row(self.welcome_card, max_width=520))

        self._cards_layout = QVBoxLayout()
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(4)
        self.feed_layout.addLayout(self._cards_layout)

        # Persistent bars mounted dynamically into the newest Spotlight card (never deleted on rebuild)
        self.quick_actions_bar = QFrame(self.command_feed)
        self.quick_actions_bar.setStyleSheet("QFrame {background: transparent; border: none;}")
        self.quick_actions_layout = QHBoxLayout(self.quick_actions_bar)
        self.quick_actions_layout.setContentsMargins(0, 6, 0, 0)
        self.quick_actions_layout.setSpacing(8)
        self.quick_actions_bar.hide()

        self.teach_bar = QFrame(self.command_feed)
        self.teach_bar.setObjectName("TeachBar")
        tbl = QHBoxLayout(self.teach_bar)
        tbl.setContentsMargins(10, 6, 10, 6)
        tbl.setSpacing(8)
        self.teach_label = QLabel(
            "Эту фразу можно привязать к личному действию:",
            self.teach_bar,
        )
        self.teach_label.setTextFormat(Qt.PlainText)
        self.teach_label.setWordWrap(True)
        self.teach_label.setStyleSheet("color:#d6fcf5;font-size:11.5px;border:none;background:transparent;")
        self.btn_teach_phrase = QPushButton("Обучить на этой фразе", self.teach_bar)
        self.btn_teach_phrase.setObjectName("TeachPhraseBtn")
        tbl.addWidget(self.teach_label, 1)
        tbl.addWidget(self.btn_teach_phrase)
        self.teach_bar.hide()

        self._cards_layout.addWidget(self.quick_actions_bar)
        self._cards_layout.addWidget(self.teach_bar)
        pl.addLayout(self._centered_row(self.feed_scroll, max_width=620), 0)

        # Elastic bottom air spacer (compresses to 0 smoothly when attention_zone opens)
        pl.addStretch(3)

        # C. Dynamic Active Attention Zone directly ABOVE the bottom input capsule
        self.attention_zone = _AttentionScrollArea(page)
        self.attention_scroll = self.attention_zone
        att_host = QWidget(self.attention_zone)
        al = QVBoxLayout(att_host)
        al.setContentsMargins(0, 0, 2, 0)
        al.setSpacing(6)
        self.attention_zone.setWidget(att_host)

        # Inline Background Operation Waiting Bar (hidden by default)
        self.waiting_bar = QFrame(att_host)
        self.waiting_bar.setObjectName("ClarifyCard")
        wgl = QHBoxLayout(self.waiting_bar)
        wgl.setContentsMargins(10, 7, 10, 7)
        wgl.setSpacing(8)
        self.waiting_label_widget = QLabel("", self.waiting_bar)
        self.waiting_label_widget.setTextFormat(Qt.PlainText)
        self.waiting_label_widget.setWordWrap(True)
        self.waiting_label_widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.waiting_label_widget.setStyleSheet("color:#b6f2fa;font-weight:600;font-size:12px;")
        self.btn_cancel_background = QPushButton("Отменить операцию", self.waiting_bar)
        self.btn_cancel_background.setObjectName("DangerBtn")
        wgl.addWidget(self.waiting_label_widget, 1)
        wgl.addWidget(self.btn_cancel_background)
        self.waiting_bar.hide()
        al.addWidget(self.waiting_bar)

        # Active Clarification Card
        self.clarify_card = QFrame(att_host)
        self.clarify_card.setObjectName("ClarifyCard")
        cl = QVBoxLayout(self.clarify_card)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(6)
        c_head = QHBoxLayout()
        c_title = QLabel("Активное уточнение", self.clarify_card)
        c_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        c_title.setStyleSheet("color:#8be6f5;font-weight:600;font-size:12px;")
        self.btn_dismiss_clarify = QPushButton("Сбросить вопрос", self.clarify_card)
        self.btn_dismiss_clarify.setStyleSheet("padding: 4px 10px;")
        c_head.addWidget(c_title, 1)
        c_head.addWidget(self.btn_dismiss_clarify)
        self.clarify_prompt = QLabel("", self.clarify_card)
        self.clarify_prompt.setWordWrap(True)
        self.clarify_prompt.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.clarify_prompt.setStyleSheet("font-weight:600;")
        self.clarify_hint = QLabel("", self.clarify_card)
        self.clarify_hint.setWordWrap(True)
        self.clarify_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.clarify_hint.setStyleSheet("color:#f3d8a4;font-size:11.5px;")
        self.clarify_opts_box = QWidget(self.clarify_card)
        self.clarify_opts_layout = QGridLayout(self.clarify_opts_box)
        self.clarify_opts_layout.setContentsMargins(0, 0, 0, 0)
        self.clarify_opts_layout.setSpacing(6)
        cl.addLayout(c_head)
        cl.addWidget(self.clarify_prompt)
        cl.addWidget(self.clarify_hint)
        cl.addWidget(self.clarify_opts_box)
        self.clarify_card.hide()
        al.addWidget(self.clarify_card)

        # Active Host Confirmation Card
        self.decision_card = QFrame(att_host)
        self.decision_card.setObjectName("DecisionCard")
        dl = QVBoxLayout(self.decision_card)
        dl.setContentsMargins(10, 6, 10, 7)
        dl.setSpacing(5)

        d_head = QHBoxLayout()
        d_title = QLabel("Требуется подтверждение владельца", self.decision_card)
        d_title.setStyleSheet("color:#ffd27a;font-weight:600;font-size:12px;")
        d_note = QLabel("Одноразовое подтверждение", self.decision_card)
        d_note.setObjectName("MutedNote")
        d_head.addWidget(d_title, 1)
        d_head.addWidget(d_note)
        dl.addLayout(d_head)

        # Blocked second request notice
        self.blocked_notice = QFrame(self.decision_card)
        self.blocked_notice.setObjectName("BlockedNotice")
        bnl = QVBoxLayout(self.blocked_notice)
        bnl.setContentsMargins(8, 6, 8, 6)
        bnl.setSpacing(5)
        self.blocked_label = QLabel("", self.blocked_notice)
        self.blocked_label.setWordWrap(True)
        self.blocked_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.blocked_label.setStyleSheet("color:#ffe9c2;font-size:11.5px;")
        bn_btns = QHBoxLayout()
        self.btn_return_plan = QPushButton("Вернуться к плану", self.blocked_notice)
        self.btn_cancel_first = QPushButton("Отменить прежний", self.blocked_notice)
        self.btn_cancel_first.setObjectName("DangerBtn")
        bn_btns.addWidget(self.btn_return_plan)
        bn_btns.addWidget(self.btn_cancel_first)
        bn_btns.addStretch(1)
        bnl.addWidget(self.blocked_label)
        bnl.addLayout(bn_btns)
        dl.addWidget(self.blocked_notice)

        self.target_view = QPlainTextEdit(self.decision_card)
        self.target_view.setObjectName("TargetView")
        self.target_view.setReadOnly(True)
        self.target_view.setMinimumHeight(52)
        self.target_view.setMaximumHeight(82)
        dl.addWidget(self.target_view)

        self.tail_chip = QLabel("", self.decision_card)
        self.tail_chip.setObjectName("TailChip")
        self.tail_chip.setWordWrap(True)
        self.tail_chip.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        dl.addWidget(self.tail_chip)

        self.params_label = QLabel("", self.decision_card)
        self.params_label.setWordWrap(True)
        self.params_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.params_label.setStyleSheet("color:#f3d8a4;font-size:11.5px;")
        dl.addWidget(self.params_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_approve = QPushButton("Принять", self.decision_card)
        self.btn_approve.setObjectName("ApproveBtn")
        self.btn_reject = QPushButton("Отменить", self.decision_card)
        self.btn_edit_in_input = QPushButton("В строку ввода", self.decision_card)
        self.btn_edit_in_input.setIconSize(QSize(13, 13))
        self.btn_edit_in_input.setIcon(make_icon("edit", 13, "#eaf4f2"))
        self.btn_edit_in_input.setToolTip(
            "Отменить текущее подтверждение и вернуть команду в строку ввода для правки"
        )
        self.btn_edit_in_input.hide()
        btn_row.addWidget(self.btn_approve)
        btn_row.addWidget(self.btn_reject)
        btn_row.addWidget(self.btn_edit_in_input)
        btn_row.addStretch(1)
        dl.addLayout(btn_row)
        self.decision_card.hide()
        al.addWidget(self.decision_card)

        # Inline Dictation Preview Card (hidden by default)
        self.dictation_card = QFrame(att_host)
        self.dictation_card.setObjectName("ClarifyCard")
        dkl = QVBoxLayout(self.dictation_card)
        dkl.setContentsMargins(10, 8, 10, 8)
        dkl.setSpacing(6)
        self.dictation_title = QLabel("Предпросмотр диктовки", self.dictation_card)
        self.dictation_title.setTextFormat(Qt.PlainText)
        self.dictation_title.setWordWrap(True)
        self.dictation_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.dictation_title.setStyleSheet("color:#8be6f5;font-weight:600;font-size:12px;")
        self.dictation_edit = QLineEdit(self.dictation_card)
        self.dictation_edit.setPlaceholderText("Текст для вставки в поле…")
        dk_btns = QHBoxLayout()
        dk_btns.setSpacing(8)
        self.btn_dictation_insert = QPushButton("Вставить", self.dictation_card)
        self.btn_dictation_insert.setObjectName("PrimaryBtn")
        self.btn_dictation_cancel = QPushButton("Отмена", self.dictation_card)
        dk_btns.addWidget(self.btn_dictation_insert)
        dk_btns.addWidget(self.btn_dictation_cancel)
        dk_btns.addStretch(1)
        dkl.addWidget(self.dictation_title)
        dkl.addWidget(self.dictation_edit)
        dkl.addLayout(dk_btns)
        self.dictation_card.hide()
        al.addWidget(self.dictation_card)

        # Inline Voice Suggestion Bar (hidden by default)
        self.suggestion_bar = QFrame(att_host)
        self.suggestion_bar.setObjectName("SuggestionBar")
        sgl = QVBoxLayout(self.suggestion_bar)
        sgl.setContentsMargins(10, 6, 10, 6)
        sgl.setSpacing(5)
        sg_top = QHBoxLayout()
        sg_top.setSpacing(6)
        self.suggestion_label = QLabel("", self.suggestion_bar)
        self.suggestion_label.setTextFormat(Qt.PlainText)
        self.suggestion_label.setWordWrap(True)
        self.suggestion_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.suggestion_label.setStyleSheet("color:#ffe8bc;font-size:11.5px;border:none;background:transparent;")
        self.btn_suggestion_dismiss = QPushButton("", self.suggestion_bar)
        self.btn_suggestion_dismiss.setObjectName("IconBtn")
        self.btn_suggestion_dismiss.setFixedSize(24, 22)
        self.btn_suggestion_dismiss.setIconSize(QSize(12, 12))
        self.btn_suggestion_dismiss.setIcon(make_icon("close", 12, "#ffe8bc"))
        self.btn_suggestion_dismiss.setAccessibleName("Скрыть подсказку")
        self.btn_suggestion_dismiss.setToolTip("Скрыть подсказку")
        sg_top.addWidget(self.suggestion_label, 1)
        sg_top.addWidget(self.btn_suggestion_dismiss)
        sg_btns = QHBoxLayout()
        sg_btns.setSpacing(6)
        self.btn_suggestion_run = QPushButton("Выполнить вариант", self.suggestion_bar)
        self.btn_suggestion_run.setObjectName("PrimaryBtn")
        self.btn_suggestion_run.setStyleSheet("padding: 4px 10px; font-size: 11.5px;")
        self.btn_suggestion_edit = QPushButton("В строку ввода", self.suggestion_bar)
        self.btn_suggestion_edit.setIconSize(QSize(13, 13))
        self.btn_suggestion_edit.setIcon(make_icon("edit", 13, "#eaf4f2"))
        self.btn_suggestion_edit.setStyleSheet("padding: 4px 10px; font-size: 11.5px;")
        self.btn_suggestion_teach = QPushButton("Обучить на этой фразе", self.suggestion_bar)
        self.btn_suggestion_teach.setObjectName("TeachPhraseBtn")
        sg_btns.addWidget(self.btn_suggestion_run)
        sg_btns.addWidget(self.btn_suggestion_edit)
        sg_btns.addWidget(self.btn_suggestion_teach)
        sg_btns.addStretch(1)
        sgl.addLayout(sg_top)
        sgl.addLayout(sg_btns)
        self.suggestion_bar.hide()
        al.addWidget(self.suggestion_bar)

        self.attention_zone.hide()
        pl.addLayout(self._centered_row(self.attention_zone, max_width=640))

        # D. Floating Bottom Glass Input Capsule (max_width=560, embedded btn_spoken_mode!)
        self.inp_panel = QFrame(page)
        self.inp_panel.setObjectName("StageInputCapsule")
        self.inp_panel.setProperty("focused", False)
        il = QHBoxLayout(self.inp_panel)
        il.setContentsMargins(6, 5, 6, 5)
        il.setSpacing(6)

        self.btn_ptt = QPushButton("", self.inp_panel)
        self.btn_ptt.setObjectName("StagePttBtn")
        self.btn_ptt.setFixedSize(34, 34)
        self.btn_ptt.setIconSize(QSize(16, 16))
        self.btn_ptt.setIcon(make_icon("mic", 16, "#051916"))
        self.btn_ptt.setProperty("pttActive", False)
        self.btn_ptt.setAccessibleName("Голосовая команда")
        self.btn_ptt.setToolTip("Разовый голосовой ввод (Ctrl+Space)")

        self.cmd_input = QLineEdit(self.inp_panel)
        self.cmd_input.setObjectName("StageCmdInput")
        self.cmd_input.setMinimumHeight(30)
        self.cmd_input.setPlaceholderText("Скажите или напишите команду…")
        self.cmd_input.installEventFilter(self)

        self.btn_spoken_mode = QPushButton("", self.inp_panel)
        self.btn_spoken_mode.setObjectName("CapsuleIconBtn")
        self.btn_spoken_mode.setFixedSize(32, 32)
        self.btn_spoken_mode.setIconSize(QSize(16, 16))
        self.btn_spoken_mode.setIcon(make_icon("speaker_off", 16, "#5c7a76"))
        self.btn_spoken_mode.setAccessibleName("Режим озвучивания")
        self.btn_spoken_mode.setToolTip("Озвучивание выключено")

        self.btn_send = QPushButton("", self.inp_panel)
        self.btn_send.setObjectName("StageSendBtn")
        self.btn_send.setFixedSize(34, 34)
        self.btn_send.setIconSize(QSize(15, 15))
        self.btn_send.setIcon(make_icon("send", 15, "#9ef5e6"))
        self.btn_send.setAccessibleName("Отправить")
        self.btn_send.setToolTip("Отправить команду (Enter)")

        il.addWidget(self.btn_ptt)
        il.addWidget(self.cmd_input, 1)
        il.addWidget(self.btn_spoken_mode)
        il.addWidget(self.btn_send)
        pl.addLayout(self._centered_row(self.inp_panel, max_width=560))

        # Hidden compatibility mirrors synced with latest result & full journal text
        self.last_result_view = QPlainTextEdit(page)
        self.last_result_view.setReadOnly(True)
        self.last_result_view.hide()
        self.journal_view = QPlainTextEdit(page)
        self.journal_view.setReadOnly(True)
        self.journal_view.hide()

        self._page_indices["commands"] = self.stack.addWidget(page)

        # Wire Commands controls
        self.btn_ptt.clicked.connect(self.push_to_talk_requested)
        self.btn_send.clicked.connect(self._emit_submit)
        self.cmd_input.returnPressed.connect(self._emit_submit)
        self.cmd_input.textEdited.connect(self.draft_changed)
        bind_card(self.btn_approve, self, self.approve_requested)
        bind_card(self.btn_reject, self, self.reject_requested)
        bind_card(self.btn_edit_in_input, self, self.edit_decision_in_input_requested)
        bind_card(self.btn_dismiss_clarify, self, self.dismiss_clarify_requested)
        self.btn_return_plan.clicked.connect(self.return_to_plan_requested)
        bind_card(self.btn_cancel_first, self, self.cancel_first_plan_requested)
        self.btn_cancel_background.clicked.connect(self.cancel_background_requested)
        self.btn_dictation_insert.clicked.connect(self._emit_dictation_apply)
        self.dictation_edit.returnPressed.connect(self._emit_dictation_apply)
        self.btn_dictation_cancel.clicked.connect(self._emit_dictation_cancel)
        self.btn_suggestion_run.clicked.connect(self.suggestion_run_requested)
        self.btn_suggestion_edit.clicked.connect(self.suggestion_edit_requested)
        self.btn_suggestion_teach.clicked.connect(self.suggestion_teach_requested)
        self.btn_suggestion_dismiss.clicked.connect(self.suggestion_dismiss_requested)
        self.btn_teach_phrase.clicked.connect(self.teach_phrase_requested)

    def _build_staged_page(self, key: str, title: str, explanation: str) -> None:
        page = QWidget(self.stack)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(10)
        h = QLabel(title, page)
        h.setObjectName("PageTitle")
        card = QFrame(page)
        card.setObjectName("PanelCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(6)
        badge = QLabel("Раздел доступен в полном режиме Desktop", card)
        badge.setStyleSheet("color:#ffd27a;font-weight:600;font-size:12px;")
        body = QLabel(explanation, card)
        body.setWordWrap(True)
        body.setObjectName("MutedNote")
        cl.addWidget(badge)
        cl.addWidget(body)
        pl.addWidget(h)
        pl.addWidget(card)
        pl.addStretch(1)
        self._page_indices[key] = self.stack.addWidget(page)

    def _build_settings_r40_page(self) -> None:
        page = QWidget(self.stack)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(10)
        h = QLabel("Настройки", page)
        h.setObjectName("PageTitle")
        card = QFrame(page)
        card.setObjectName("PanelCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)
        note = QLabel(
            "Настройки в этом окне недоступны. Используйте обычное окно Desktop.",
            card,
        )
        note.setWordWrap(True)
        note.setObjectName("MutedNote")
        self.btn_save_settings = QPushButton("О настройках", card)
        self.btn_save_settings.setObjectName("PrimaryBtn")
        self.settings_feedback = QLabel("", card)
        self.settings_feedback.setStyleSheet("color:#8df5e5;font-size:12px;")
        self.settings_feedback.setWordWrap(True)
        self.settings_feedback.hide()
        cl.addWidget(note)
        cl.addWidget(self.btn_save_settings, 0, Qt.AlignLeft)
        cl.addWidget(self.settings_feedback)
        pl.addWidget(h)
        pl.addWidget(card)
        pl.addStretch(1)
        self.btn_save_settings.clicked.connect(self.settings_save_requested)
        self._page_indices["settings"] = self.stack.addWidget(page)

    def _build_diagnostics_page(self) -> None:
        page = QWidget(self.stack)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(10)
        h = QLabel("Диагностика", page)
        h.setObjectName("PageTitle")
        card = QFrame(page)
        card.setObjectName("PanelCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)
        note = QLabel(
            "Служебные коды операций и состояние VoiceState вынесены сюда, "
            "чтобы не перегружать основной экран «Сцена Ядра».",
            card,
        )
        note.setWordWrap(True)
        note.setObjectName("MutedNote")
        self.diag_view = QPlainTextEdit(card)
        self.diag_view.setReadOnly(True)
        self.diag_view.setMinimumHeight(140)
        cl.addWidget(note)
        cl.addWidget(self.diag_view, 1)
        pl.addWidget(h)
        pl.addWidget(card, 1)
        self._page_indices["diagnostics"] = self.stack.addWidget(page)

    def show_settings_feedback(self, text: str) -> None:
        if self.settings_feedback is None:
            return
        self.settings_feedback.setText(text)
        self.settings_feedback.show()

    def _emit_submit(self) -> None:
        txt = self.cmd_input.text().strip()
        if txt:
            self.submit_requested.emit(txt, self.card_id)

    def _emit_dictation_apply(self) -> None:
        if self._dictation_uid:
            self.dictation_apply_requested.emit(
                self._dictation_uid,
                self._dictation_skill,
                self.dictation_edit.text(),
            )

    def _emit_dictation_cancel(self) -> None:
        if self._dictation_uid:
            self.dictation_cancel_requested.emit(self._dictation_uid)

    def _current_memory_fact_count(self) -> int:
        idx = self._page_indices.get("chat")
        if idx is not None:
            cp = self.stack.widget(idx)
            if cp is not None and hasattr(cp, "_memory_store"):
                try:
                    return int(cp._memory_store().count_facts())
                except Exception:
                    return 0
        return 0

    def open_memory_screen(self) -> None:
        """Switch directly to LearningPage («Обучение и память») on the «Что я помню» tab scrolled to top."""
        self.set_drawer_open(False)
        self.select_page("learning")
        idx = self._page_indices.get("learning")
        if idx is not None:
            lp = self.stack.widget(idx)
            if lp is not None and hasattr(lp, "focus_memory_card"):
                lp.focus_memory_card()
        self.open_memory_requested.emit()

    def open_seed_lab_screen(self) -> None:
        """Switch directly to LearningPage («Обучение и память») on the «Своя сеть · Skynet-Seed» tab."""
        self.set_drawer_open(False)
        self.select_page("learning")
        idx = self._page_indices.get("learning")
        if idx is not None:
            lp = self.stack.widget(idx)
            if lp is not None and hasattr(lp, "focus_seed_lab_card"):
                lp.focus_seed_lab_card()

    def select_page(self, key: str) -> None:
        idx = self._page_indices.get(key)
        if idx is None:
            return
        self._current_page = key
        is_stage = key == "commands"
        if not is_stage:
            self._last_secondary_page = key
        self.stack.setCurrentIndex(idx)
        self.header.setProperty("stageMode", is_stage)
        self.header.style().unpolish(self.header)
        self.header.style().polish(self.header)
        self.header_orb_slot.setVisible(not is_stage)
        self.status_dot.setVisible(is_stage)
        self.brand_label.setVisible(is_stage)
        self.brand_sep.setVisible(is_stage)
        self.section_nav_bar.setVisible(not is_stage)
        if self.sections_popover is not None:
            self.sections_popover.set_current_page(key)
            if self.sections_popover.isVisible():
                self.sections_popover.hide()
                self.sections_popover._last_external_hide_mono = 0.0
        self._sync_header_nav_highlights()
        for k, btn in self._nav_buttons.items():
            is_act = k == key
            btn.setProperty("active", is_act)
            ik = self._nav_icon_kinds.get(k)
            if ik:
                btn.setIcon(make_icon(ik, 13, "#9af8e8" if is_act else "#9ab3ae"))
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if not is_stage and self.drawer.isVisible():
            self.set_drawer_open(False)
        if self._mounted_orb is not None and self._mounted_orb.parent() in (
            self.stage_orb_slot,
            self.header_orb_slot,
        ):
            self.mount_orb(self._mounted_orb)
        if is_stage:
            self._cmd_page_layout.activate()
            self._sync_spotlight_feed_geometry()
            self._sync_orb_center_repaint()
        self.update()
        self.page_selected.emit(key)

    def _sync_spotlight_feed_geometry(self) -> None:
        """Keep `command_feed` centered and full-viewport-wide without shrinking while hidden in QStackedWidget."""
        if self.feed_cards:
            top_card = self.feed_cards[0]
            if top_card.layout() is not None:
                top_card.layout().activate()
        self._cards_layout.activate()
        self.feed_layout.activate()
        vp_w = self.feed_scroll.viewport().width()
        if vp_w > 0:
            if self.command_feed.hasHeightForWidth():
                target_h = max(self.command_feed.sizeHint().height(), self.command_feed.heightForWidth(vp_w))
            else:
                target_h = self.command_feed.sizeHint().height()
            self.command_feed.resize(vp_w, max(0, target_h))
        self.feed_scroll.updateGeometry()

    def install_production_pages(self, pages: dict[str, QWidget], *, app_version: str, profile_label: str) -> None:
        """Replace staged placeholders with real production Desktop pages."""
        self._production_mode = True
        titles = {
            "chat": "Диалог с Ядром",
            "learning": "Обучение",
            "reminders": "Напоминания",
            "capture": "Окна и запись",
            "tunnels": "Туннели",
            "settings": "Настройки",
            "diagnostics": "Диагностика",
        }
        for key, title in titles.items():
            if key in self._nav_buttons:
                self._nav_buttons[key].setText(title)
        for key, widget in pages.items():
            old_idx = self._page_indices.get(key)
            if old_idx is not None:
                old_widget = self.stack.widget(old_idx)
                self.stack.removeWidget(old_widget)
                if key == "diagnostics":
                    self.diag_view = None
                elif key == "settings":
                    self.btn_save_settings = None
                    self.settings_feedback = None
                old_widget.deleteLater()
                self._page_indices = {
                    k: (i - 1 if i > old_idx else i)
                    for k, i in self._page_indices.items()
                    if k != key
                }
            self._page_indices[key] = self.stack.addWidget(widget)
        self.btn_classic_ui.hide()
        self.sidebar_footer.setText(f"{app_version}\nПрофиль: {profile_label}")
        self.setWindowTitle(f"SkynetVS {lab_release.VERSION}")

    def closeEvent(self, event) -> None:
        if callable(self._close_handler):
            self._close_handler(event)
            return
        super().closeEvent(event)

    def set_workarea(self, rect: QRect) -> None:
        prev_workarea = QRect(self._workarea)
        self._workarea = QRect(rect)
        pad = 10
        frame_dw = max(0, self.frameGeometry().width() - self.geometry().width())
        frame_dh = max(0, self.frameGeometry().height() - self.geometry().height())
        # Reserve standard Win32 titlebar/border overhead before first show on Windows QPA
        if frame_dh == 0 and not (self.windowFlags() & Qt.FramelessWindowHint):
            frame_dw, frame_dh = 16, 38
        max_client_w = max(620, rect.width() - pad * 2 - frame_dw)
        max_client_h = max(420, rect.height() - pad * 2 - frame_dh)
        w = min(1180, max_client_w)
        h = min(660, max_client_h)
        self.setMinimumSize(min(620, w), min(420, h))
        self.setMaximumSize(16777215, 16777215)
        if self.parentWidget() is None:
            cur_flags = self.windowFlags()
            if (
                not (cur_flags & Qt.WindowMinimizeButtonHint)
                or not (cur_flags & Qt.WindowMaximizeButtonHint)
                or not (cur_flags & Qt.WindowCloseButtonHint)
            ):
                self.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
                self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
                self.setWindowFlag(Qt.WindowCloseButtonHint, True)
                self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        keep_custom = (
            self._initial_workarea_applied
            and (
                self.isMaximized()
                or self.isFullScreen()
                or (
                    self._user_resized_custom
                    and (
                        rect == prev_workarea
                        or (self.width() <= max_client_w and self.height() <= max_client_h)
                    )
                )
            )
        )
        self._default_workarea_size = QSize(w, h)
        if not keep_custom:
            self._in_workarea_apply = True
            try:
                if self._initial_workarea_applied and self._user_resized_custom:
                    target_w = min(self.width(), max_client_w)
                    target_h = min(self.height(), max_client_h)
                else:
                    target_w, target_h = w, h
                    self._user_resized_custom = False
                self.resize(target_w, target_h)
                total_w = target_w + frame_dw
                total_h = target_h + frame_dh
                x = rect.left() + max(pad, (rect.width() - total_w) // 2)
                y = rect.top() + max(pad, (rect.height() - total_h) // 2)
                self.move(x, y)
            finally:
                self._in_workarea_apply = False
        self._initial_workarea_applied = True

        self._apply_height_adaptation()
        self._position_drawer()
        self._reposition_sections_popover()
        self.update()

    def mount_orb(self, orb_widget: QWidget) -> None:
        self._mounted_orb = orb_widget
        if self._connected_orb_tick is not orb_widget:
            if self._connected_orb_tick is not None:
                old_sig = getattr(self._connected_orb_tick, "ticked", None)
                if old_sig is not None:
                    try:
                        old_sig.disconnect(self._on_orb_ticked)
                    except (TypeError, RuntimeError):
                        pass
            new_sig = getattr(orb_widget, "ticked", None)
            if new_sig is not None:
                new_sig.connect(self._on_orb_ticked)
            self._connected_orb_tick = orb_widget
        is_stage = self._current_page == "commands"
        target_slot = self.stage_orb_slot if is_stage else self.header_orb_slot
        target_layout = self.stage_orb_slot_layout if is_stage else self.header_orb_slot_layout
        want_side = self.target_orb_size()
        if is_stage:
            self.stage_orb_slot.setFixedSize(want_side, want_side)
        if orb_widget.parent() is not target_slot:
            orb_widget.setParent(target_slot)
            target_layout.addWidget(orb_widget, 0, Qt.AlignCenter)
            orb_widget.show()
        if orb_widget.width() != want_side or orb_widget.height() != want_side:
            orb_widget.set_side(want_side)

    def update_mic_level(self, level: float, db_fs: float, *, active: bool) -> None:
        self.mic_meter.set_reading(level, db_fs, active=active)

    def _sync_stage_hud_layout(self) -> None:
        if not hasattr(self, "hud_wing_left"):
            return
        if not self._show_stage_hud:
            self.hud_wing_left.hide()
            self.hud_wing_right.hide()
            self.stage_hud_compact_pill.hide()
            return
        bw = self._body_container.width()
        if bw <= 0:
            bw = self.width()
        if self.drawer.isVisible() and bw >= 760:
            avail_w = bw - self._drawer_width()
        elif self.drawer.isVisible():
            avail_w = bw - self._drawer_width()
        else:
            avail_w = bw
        show_wings = (avail_w >= 760) and (not self._is_low_height())
        self.hud_wing_left.setVisible(show_wings)
        self.hud_wing_right.setVisible(show_wings)
        self.stage_hud_compact_pill.setVisible(not show_wings)

    def apply_stage_telemetry(self, state: UIState) -> None:
        show_hud = bool(getattr(state, "show_stage_hud", True))
        self._show_stage_hud = show_hud
        self._sync_stage_hud_layout()
        if not show_hud:
            return
        tel = getattr(state, "telemetry", None)
        if tel is None:
            return
        cpu = max(0.0, min(100.0, float(getattr(tel, "cpu_percent", 0.0) or 0.0)))
        ram = max(0.0, float(getattr(tel, "ram_total_mb", 0.0) or 0.0))
        core_ram = max(0.0, float(getattr(tel, "core_ram_mb", 0.0) or 0.0))
        stt_ram = max(0.0, float(getattr(tel, "stt_ram_mb", 0.0) or 0.0))
        tts_ram = max(0.0, float(getattr(tel, "tts_ram_mb", 0.0) or 0.0))
        llm_ram = max(0.0, float(getattr(tel, "llm_ram_mb", 0.0) or 0.0))
        vram = max(0.0, float(getattr(tel, "vram_total_mb", 0.0) or 0.0))
        stt_vram = max(0.0, float(getattr(tel, "stt_vram_mb", 0.0) or 0.0))
        tts_vram = max(0.0, float(getattr(tel, "tts_vram_mb", 0.0) or 0.0))
        llm_vram = max(0.0, float(getattr(tel, "llm_vram_mb", 0.0) or 0.0))
        gpu_mode = str(getattr(tel, "gpu_mode", "parked") or "parked")
        stack_lbl = str(getattr(tel, "stack_label", "Zero-Vosk · FP16") or "Zero-Vosk · FP16")
        ttfa = getattr(tel, "last_turn_ttfa_ms", None)
        tunnel_lbl = str(getattr(tel, "tunnel_label", "") or "").strip()

        pc_cpu = max(0.0, min(100.0, float(getattr(tel, "pc_cpu_percent", 0.0) or 0.0)))
        pc_cpu_ghz = getattr(tel, "pc_cpu_ghz", None)
        pc_cpu_temp_c = getattr(tel, "pc_cpu_temp_c", None)
        pc_ram_used_gb = max(0.0, float(getattr(tel, "pc_ram_used_gb", 0.0) or 0.0))
        pc_ram_total_gb = max(0.0, float(getattr(tel, "pc_ram_total_gb", 0.0) or 0.0))
        pc_ram_pct = max(0.0, min(100.0, float(getattr(tel, "pc_ram_percent", 0.0) or 0.0)))
        nvml_ok = bool(getattr(tel, "nvml_available", False))
        gpu_ok = bool(nvml_ok or getattr(tel, "gpu_telemetry_available", False))
        gpu_is_igpu = bool(getattr(tel, "gpu_is_integrated", False))
        gpu_name = str(getattr(tel, "gpu_name", "") or "").strip()
        gpu_util = max(0.0, min(100.0, float(getattr(tel, "gpu_util_percent", 0.0) or 0.0)))
        gpu_temp_c = getattr(tel, "gpu_temp_c", None)
        gpu_vram_used_mb = max(0.0, float(getattr(tel, "gpu_vram_used_mb", 0.0) or 0.0))
        gpu_vram_total_mb = max(0.0, float(getattr(tel, "gpu_vram_total_mb", 0.0) or 0.0))
        if gpu_vram_used_mb > 0.0:
            vram = min(vram, gpu_vram_used_mb)
        on_battery = bool(getattr(tel, "on_battery", False))
        battery_percent = getattr(tel, "battery_percent", None)
        eco_battery_active = bool(getattr(tel, "eco_battery_active", False))

        # Card 1: CPU (PC + AI share + named CPU brand header)
        cpu_brand = str(getattr(state, "pc_cpu_name", "") or getattr(tel, "pc_cpu_name", "") or "").strip()
        full_cpu_cap = f"CPU · {cpu_brand}" if cpu_brand else "CPU · ПРОЦЕССОР"
        self.hud_cpu_ai_badge.setText(f"ИИ {cpu:.1f}%")
        card_w = self.hud_card_cpu.contentsRect().width()
        if card_w < 100:
            card_w = 206
        inner_w = max(80, card_w - 20)
        fm_badge = QFontMetrics(self.hud_cpu_ai_badge.font())
        badge_w = max(
            self.hud_cpu_ai_badge.sizeHint().width(),
            fm_badge.horizontalAdvance(self.hud_cpu_ai_badge.text()) + 10,
        )
        avail_w = max(48, inner_w - badge_w - 6)
        fm_cap = QFontMetrics(self.hud_cpu_cap.font())
        self.hud_cpu_cap.setText(fm_cap.elidedText(full_cpu_cap, Qt.ElideRight, avail_w))
        self.hud_cpu_value.setText(f"{pc_cpu:.0f}%" if pc_ram_total_gb > 0.0 or pc_cpu > 0.0 else f"{cpu:.1f}%")
        has_cpu_ghz = isinstance(pc_cpu_ghz, (int, float)) and not isinstance(pc_cpu_ghz, bool) and float(pc_cpu_ghz) > 0.0
        cpu_temp_int: int | None = None
        if isinstance(pc_cpu_temp_c, (int, float)) and not isinstance(pc_cpu_temp_c, bool):
            t_cand = int(round(float(pc_cpu_temp_c)))
            if 15 <= t_cand <= 115:
                cpu_temp_int = t_cand
        if has_cpu_ghz and cpu_temp_int is not None:
            self.hud_cpu_ghz.setText(f"{float(pc_cpu_ghz):.2f} ГГц · {cpu_temp_int} °C")
        elif has_cpu_ghz:
            self.hud_cpu_ghz.setText(f"{float(pc_cpu_ghz):.2f} ГГц")
        elif cpu_temp_int is not None:
            self.hud_cpu_ghz.setText(f"{cpu_temp_int} °C")
        else:
            self.hud_cpu_ghz.setText("")
        self.hud_cpu_bar.setValue(int(round(pc_cpu if (pc_ram_total_gb > 0.0 or pc_cpu > 0.0) else cpu)))
        ghz_tip = f" · {float(pc_cpu_ghz):.2f} ГГц" if has_cpu_ghz else ""
        cpu_temp_tip = f" · {cpu_temp_int} °C" if cpu_temp_int is not None else ""
        cpu_title_tip = f"{cpu_brand}: " if cpu_brand else "ПК CPU: "
        cpu_tip = f"{cpu_title_tip}{pc_cpu:.1f}%{ghz_tip}{cpu_temp_tip} · Доля Скайнет: {cpu:.1f}%"
        if isinstance(battery_percent, int) and not isinstance(battery_percent, bool):
            pwr_lbl = f"батарея {battery_percent}%" if on_battery else f"сеть AC ({battery_percent}%)"
            eco_lbl = " · Эко (30 FPS / выгрузка ИИ 15 с)" if eco_battery_active else ""
            cpu_tip += f"\nПитание: {pwr_lbl}{eco_lbl}"
        self.hud_card_cpu.setToolTip(cpu_tip)

        # Card 2: ОЗУ (PC + AI share)
        self.hud_ram_ai_badge.setText(_format_ai_mem_compact(ram))
        if pc_ram_total_gb > 0.0:
            total_gb_int = max(1, int(round(pc_ram_total_gb)))
            self.hud_ram_value.setText(f"{pc_ram_used_gb:.1f} ГБ")
            self.hud_ram_sub.setText(f"из {total_gb_int} ГБ")
            self.hud_ram_bar.setRange(0, 1000)
            self.hud_ram_bar.setValue(max(0, min(1000, int(round(pc_ram_pct * 10.0)))))
            ram_tip = (
                f"ОЗУ ПК: {pc_ram_used_gb:.1f} из {pc_ram_total_gb:.1f} ГБ ({pc_ram_pct:.0f}%)\n"
                f"Скайнет: {ram:.0f} МБ (Ядро: {core_ram:.0f} · Слух: {stt_ram:.0f} · Голос: {tts_ram:.0f} · LLM: {llm_ram:.0f} МБ)"
            )
        else:
            self.hud_ram_value.setText(f"{ram:.0f} МБ")
            self.hud_ram_sub.setText("Скайнет")
            self.hud_ram_bar.setRange(0, 1000)
            self.hud_ram_bar.setValue(0)
            ram_tip = f"Ядро и UI: {core_ram:.0f} МБ · Слух: {stt_ram:.0f} МБ · Голос: {tts_ram:.0f} МБ · LLM: {llm_ram:.0f} МБ"
        self.hud_card_ram.setToolTip(ram_tip)
        self.hud_wing_left.setToolTip(ram_tip)

        # Card 3: GPU (model in header with QFontMetrics elide + temperature / iGPU; core % + live latency right)
        has_raw_ttfa = isinstance(ttfa, (int, float)) and not isinstance(ttfa, bool) and float(ttfa) > 0.0
        ttfa_age = getattr(tel, "last_turn_ttfa_age_s", None)
        is_parked_gpu = gpu_mode in ("parked", "gaming_parked")
        is_stale_cold = (
            has_raw_ttfa
            and float(ttfa) >= 2000.0
            and isinstance(ttfa_age, (int, float))
            and not isinstance(ttfa_age, bool)
            and float(ttfa_age) > 45.0
        )
        show_ttfa = has_raw_ttfa and (not is_parked_gpu) and (not is_stale_cold)
        if show_ttfa:
            human_ttfa = _format_ttfa_human(float(ttfa))
            ttfa_txt = human_ttfa
            gpu_sub_txt = f"отклик {human_ttfa}"
        else:
            calm_lbl = "Парк" if (has_raw_ttfa and is_parked_gpu) else "Готов"
            ttfa_txt = calm_lbl
            gpu_sub_txt = calm_lbl
        self.hud_stack_label.setText(stack_lbl)
        self.hud_ttfa_value.setText(ttfa_txt)
        self.hud_tunnel_label.setText(tunnel_lbl)
        if gpu_ok:
            has_gpu_temp = isinstance(gpu_temp_c, (int, float)) and not isinstance(gpu_temp_c, bool)
            temp_hot = has_gpu_temp and int(gpu_temp_c) >= 78
            if has_gpu_temp:
                self.hud_gpu_temp.setText(f"{int(gpu_temp_c)} °C")
            elif gpu_is_igpu:
                self.hud_gpu_temp.setText("iGPU")
            else:
                self.hud_gpu_temp.setText("—")
            full_gpu_cap = f"GPU · {gpu_name}" if gpu_name else "GPU"
            gpu_card_w = self.hud_card_gpu.contentsRect().width()
            if gpu_card_w < 100:
                gpu_card_w = 206
            gpu_inner_w = max(80, gpu_card_w - 20)
            fm_gt = QFontMetrics(self.hud_gpu_temp.font())
            gt_w = max(
                self.hud_gpu_temp.sizeHint().width(),
                fm_gt.horizontalAdvance(self.hud_gpu_temp.text()) + 8,
            )
            gpu_avail_w = max(48, gpu_inner_w - gt_w - 6)
            fm_gcap = QFontMetrics(self.hud_gpu_cap.font())
            self.hud_gpu_cap.setText(fm_gcap.elidedText(full_gpu_cap, Qt.ElideRight, gpu_avail_w))
            self.hud_gpu_value.setText(f"{gpu_util:.0f}%")
            self.hud_gpu_name.setText(gpu_sub_txt)
            temp_tone = "hot" if temp_hot else "normal"
            self.hud_gpu_bar.setValue(int(round(gpu_util)))
            temp_tip = f" · {int(gpu_temp_c)} °C" if has_gpu_temp else (" · iGPU" if gpu_is_igpu else "")
            gpu_tip = f"GPU: {gpu_name or 'GPU'} ({gpu_util:.0f}%{temp_tip})\nСтек: {stack_lbl} · Отклик: {ttfa_txt}"
        else:
            short_stack = stack_lbl.split("·")[0].strip() if stack_lbl else "CPU"
            self.hud_gpu_cap.setText("GPU")
            self.hud_gpu_value.setText("—")
            self.hud_gpu_name.setText(gpu_sub_txt if (show_ttfa or has_raw_ttfa) else short_stack)
            self.hud_gpu_temp.setText("CPU" if gpu_mode == "cpu_only" else "—")
            temp_tone = "normal"
            self.hud_gpu_bar.setValue(0)
            gpu_tip = f"Датчики GPU недоступны\nСтек: {stack_lbl} · Отклик: {ttfa_txt}"
        if tunnel_lbl:
            gpu_tip += f"\n{tunnel_lbl}"
        if self.hud_gpu_temp.property("tempTone") != temp_tone:
            self.hud_gpu_temp.setProperty("tempTone", temp_tone)
            self.hud_gpu_temp.style().unpolish(self.hud_gpu_temp)
            self.hud_gpu_temp.style().polish(self.hud_gpu_temp)
        self.hud_card_gpu.setToolTip(gpu_tip)

        # Card 4: VRAM (universal GPU total scale from NVML / ADL2 / DXGI + compact AI badge)
        if gpu_mode == "warm_gpu":
            badge_text = _format_ai_mem_compact(vram)
            badge_tone, compact_tag = "warm", "Тёплый GPU"
        elif gpu_mode == "gaming_parked":
            badge_text, badge_tone, compact_tag = "ИИ · ИГРА", "gaming", "Игра"
        elif gpu_mode == "cpu_only":
            badge_text, badge_tone, compact_tag = "CPU", "cpu", "CPU"
        else:
            badge_text = "ИИ 0 МБ · ПАРК" if vram <= 0.0 else _format_ai_mem_compact(vram)
            badge_tone, compact_tag = "parked", "Парковка"

        self.hud_gpu_badge.setText(badge_text)
        if self.hud_gpu_badge.property("gpuTone") != badge_tone:
            self.hud_gpu_badge.setProperty("gpuTone", badge_tone)
            self.hud_gpu_badge.style().unpolish(self.hud_gpu_badge)
            self.hud_gpu_badge.style().polish(self.hud_gpu_badge)

        eco_pill_suffix = ""
        if eco_battery_active:
            if isinstance(battery_percent, int) and not isinstance(battery_percent, bool):
                eco_pill_suffix = f" · Эко · {battery_percent}%"
            else:
                eco_pill_suffix = " · Эко"

        if gpu_ok and gpu_vram_total_mb > 0.0:
            bar_max = max(1, int(round(gpu_vram_total_mb)))
            self.hud_vram_bar.setRange(0, bar_max)
            self.hud_vram_bar.setValue(max(0, min(bar_max, int(round(gpu_vram_used_mb)))))
            ram_tot_pill = max(1, int(round(pc_ram_total_gb))) if pc_ram_total_gb > 0 else 0
            if gpu_vram_total_mb >= 1024.0:
                vram_total_gb = max(1, int(round(gpu_vram_total_mb / 1024.0)))
                self.hud_vram_value.setText(f"{gpu_vram_used_mb / 1024.0:.1f} ГБ")
                self.hud_vram_sub.setText(f"из {vram_total_gb} ГБ")
                vram_tip = (
                    f"VRAM видеокарты: {gpu_vram_used_mb / 1024.0:.2f} из {gpu_vram_total_mb / 1024.0:.1f} ГБ\n"
                    f"Скайнет — STT: {stt_vram:.0f} МБ · TTS: {tts_vram:.0f} МБ · LLM: {llm_vram:.0f} МБ · Режим: {compact_tag}"
                )
                self.stage_hud_compact_pill.setText(
                    f"CPU {pc_cpu:.0f}% · ОЗУ {pc_ram_used_gb:.1f}/{ram_tot_pill} ГБ · "
                    f"GPU {gpu_util:.0f}% · VRAM {gpu_vram_used_mb / 1024.0:.1f}/{vram_total_gb} ГБ [{compact_tag}]{eco_pill_suffix}"
                )
            else:
                vram_total_mb_i = max(1, int(round(gpu_vram_total_mb)))
                self.hud_vram_value.setText(f"{gpu_vram_used_mb:.0f} МБ")
                self.hud_vram_sub.setText(f"из {vram_total_mb_i} МБ")
                vram_tip = (
                    f"VRAM видеокарты: {gpu_vram_used_mb:.0f} из {vram_total_mb_i} МБ\n"
                    f"Скайнет — STT: {stt_vram:.0f} МБ · TTS: {tts_vram:.0f} МБ · LLM: {llm_vram:.0f} МБ · Режим: {compact_tag}"
                )
                self.stage_hud_compact_pill.setText(
                    f"CPU {pc_cpu:.0f}% · ОЗУ {pc_ram_used_gb:.1f}/{ram_tot_pill} ГБ · "
                    f"GPU {gpu_util:.0f}% · VRAM {gpu_vram_used_mb:.0f}/{vram_total_mb_i} МБ [{compact_tag}]{eco_pill_suffix}"
                )
        else:
            self.hud_vram_value.setText(f"{vram:.0f} МБ")
            self.hud_vram_sub.setText("ИИ VRAM")
            if vram > 0.0:
                bar_max = max(8192, int(round(vram * 1.25)))
                self.hud_vram_bar.setRange(0, bar_max)
                self.hud_vram_bar.setValue(min(bar_max, int(round(vram))))
            else:
                self.hud_vram_bar.setRange(0, 100)
                self.hud_vram_bar.setValue(0)
            vram_tip = f"STT: {stt_vram:.0f} МБ · TTS: {tts_vram:.0f} МБ · LLM: {llm_vram:.0f} МБ · Режим: {compact_tag}"
            self.stage_hud_compact_pill.setText(
                f"CPU {cpu:.1f}% · ОЗУ {ram:.0f} МБ · VRAM {vram:.0f} МБ [{compact_tag}]{eco_pill_suffix}"
            )
        self.hud_card_vram.setToolTip(vram_tip)
        self.hud_wing_right.setToolTip(f"{gpu_tip}\n{vram_tip}")

    def apply_stage_live_data(self, state: UIState) -> None:
        rem = getattr(state, "timer_remaining_sec", None)
        if rem is not None:
            self.stage_timer_pill.setText(_format_timer_span(rem))
            self.stage_timer_pill.setVisible(True)
        else:
            self.stage_timer_pill.setVisible(False)
            self.stage_timer_pill.setText("")
        self.apply_stage_telemetry(state)
        self.drawer.apply_live_data(state)

    def apply_state(self, state: UIState) -> None:
        self.card_id = state.card_id()
        vs = state.voice_state
        calm_standby_address = (vs.core == Core.STANDBY and vs.mic == Mic.ADDRESS)
        self.voice_title.setText("Дежурный приём" if calm_standby_address else CORE_LABELS[vs.core])

        want_style = str(getattr(state, "orb_style", "salvation_ruby") or "salvation_ruby")
        want_wave = bool(getattr(state, "orb_voice_wave", True))
        want_neural_bg = bool(getattr(state, "stage_neural_bg", True))
        if want_style != self._orb_style or want_neural_bg != self._stage_neural_bg:
            self._orb_style = want_style
            self._stage_neural_bg = want_neural_bg
            self.update()
        if want_wave != self._orb_voice_wave:
            self._orb_voice_wave = want_wave
            if self._mounted_orb is not None and hasattr(self._mounted_orb, "set_voice_wave"):
                self._mounted_orb.set_voice_wave(want_wave)
        elif (
            self._current_page != "settings"
            and self._mounted_orb is not None
            and hasattr(self._mounted_orb, "set_voice_wave")
            and getattr(self._mounted_orb, "voice_wave", True) != want_wave
        ):
            self._mounted_orb.set_voice_wave(want_wave)

        # Semantic aura & header status dot tone
        if vs.core == Core.ERROR or vs.mic in (Mic.ERROR, Mic.UNKNOWN):
            aura = "error"
        elif vs.core == Core.CONFIRMING or state.has_active_decision():
            aura = "confirm"
        elif vs.core in (Core.SPEAKING, Core.RECEIVING, Core.PROCESSING, Core.WAKING, Core.STANDBY) or vs.mic in (
            Mic.ADDRESS,
            Mic.COMMAND,
            Mic.INTERRUPT,
        ):
            aura = "active"
        else:
            aura = "idle"
        self.status_dot.set_tone(aura)
        if aura != self._stage_aura:
            self._stage_aura = aura
            self.update()

        # Keep mic_pill text and mic_meter reading synced on every tick,
        # but HIDE both widgets when mic is closed (Mic.OFF) to keep the header clean!
        self.mic_pill.setText(MIC_LABELS[vs.mic])
        mic_tone = (
            "unknown"
            if vs.mic == Mic.UNKNOWN
            else "error"
            if vs.mic == Mic.ERROR
            else "active"
            if vs.mic in (Mic.COMMAND, Mic.INTERRUPT, Mic.ADDRESS)
            else "normal"
        )
        if self.mic_pill.property("micTone") != mic_tone:
            self.mic_pill.setProperty("micTone", mic_tone)
            self.mic_pill.style().unpolish(self.mic_pill)
            self.mic_pill.style().polish(self.mic_pill)
        mic_visible = vs.mic != Mic.OFF
        self.mic_pill.setVisible(mic_visible and not calm_standby_address)
        self.mic_meter.setVisible(mic_visible)
        self.update_mic_level(
            state.mic_level,
            state.mic_db,
            active=vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT),
        )

        # Delicate centered live voice subtitle (hidden in ordinary quiet idle!)
        cw_active = bool(getattr(state, "command_window_active", False))
        cw_rem = max(0, int(getattr(state, "command_window_remaining_sec", 0) or 0))
        cw_paused = bool(getattr(state, "command_window_paused", False))
        df_active = bool(getattr(state, "dialogue_followup_active", False))
        df_rem = max(0, int(getattr(state, "dialogue_followup_remaining_sec", 0) or 0))
        dict_active = bool(getattr(state, "dictation_active", False))
        sub_tone = "normal"
        if dict_active:
            sub_txt = "Живая диктовка активна · говорите текст («Заверши диктовку» — выход)"
            sub_tone = "dictation"
        elif vs.core == Core.SPEAKING:
            sub_txt = "Отвечаю голосом…"
        elif df_active:
            sub_tone = "cmd_window"
            if df_rem > 0:
                sub_txt = f"Живая беседа · {df_rem} с"
            else:
                sub_txt = "Живая беседа"
        elif cw_active and not cw_paused and (
            vs.mic in (Mic.COMMAND, Mic.OPENING) or vs.core in (Core.RECEIVING, Core.STANDBY, Core.WAKING)
        ):
            sub_tone = "cmd_window"
            if cw_rem > 0:
                sub_txt = f"Окно команд · говорите без «Скайнет» ({cw_rem} с)…"
            else:
                sub_txt = "Окно команд · говорите без «Скайнет»…"
        elif vs.core == Core.RECEIVING and vs.mic in (Mic.COMMAND, Mic.INTERRUPT):
            sub_txt = "Слушаю команду…"
        elif vs.core == Core.PROCESSING:
            sub_txt = "Обрабатываю запрос…"
        elif vs.core == Core.WAKING:
            sub_txt = "Просыпаюсь…"
        elif state.voice_allowed and vs.mic == Mic.ADDRESS:
            sub_txt = "Жду обращения «Скайнет»…"
        else:
            sub_txt = ""
        if self.voice_sub.property("subTone") != sub_tone:
            self.voice_sub.setProperty("subTone", sub_tone)
            self.voice_sub.style().unpolish(self.voice_sub)
            self.voice_sub.style().polish(self.voice_sub)
        self.voice_sub.setText(sub_txt)
        self.voice_sub.setVisible(bool(sub_txt))

        self.perm_pill.setText("Голос разрешён" if state.voice_allowed else "Голос выключен")
        self.decision_pill.setVisible(state.has_active_decision())
        self.btn_interrupt.setVisible(vs.core == Core.SPEAKING)
        self.btn_interrupt.setEnabled(vs.core == Core.SPEAKING)

        # Standby voice pill button in header
        voice_on = bool(state.voice_allowed)
        if voice_on != self._last_voice_allowed:
            self._last_voice_allowed = voice_on
            self.btn_voice.setText("Дежурство")
            self.btn_voice.setIcon(
                make_icon("mic", 14, "#6cf2dc") if voice_on else make_icon("mic_off", 14, "#85a6a2")
            )
            self.btn_voice.setToolTip(
                "Дежурный микрофон включён — нажмите, чтобы выключить"
                if voice_on
                else "Включить дежурный микрофон по фразе «Скайнет»"
            )
            self.btn_voice.setProperty("voiceActive", voice_on)
            self.btn_voice.style().unpolish(self.btn_voice)
            self.btn_voice.style().polish(self.btn_voice)

        # Spoken mode monochrome vector icon embedded inside the bottom input capsule
        spoken_mode = str(getattr(state, "spoken_mode", "off") or "off")
        if spoken_mode != self._last_spoken_mode:
            self._last_spoken_mode = spoken_mode
            self.btn_spoken_mode.setText("")
            if spoken_mode == "always":
                self.btn_spoken_mode.setIcon(make_icon("speaker_all", 16, "#7beadf"))
                self.btn_spoken_mode.setToolTip("Озвучивать все ответы (текст и голос)")
            elif spoken_mode == "voice_only":
                self.btn_spoken_mode.setIcon(make_icon("speaker_voice", 16, "#9ec4be"))
                self.btn_spoken_mode.setToolTip("Озвучивать только голосовые команды и уведомления")
            else:
                self.btn_spoken_mode.setIcon(make_icon("speaker_off", 16, "#5c7a76"))
                self.btn_spoken_mode.setToolTip("Озвучивание выключено")

        self.btn_mode.setText("Режим Б" if state.behavior.value == "B" else "Режим А")

        unread = int(getattr(state, "unread_count", 0) or 0)
        has_badge = unread > 0
        if has_badge != self._last_drawer_badge:
            self._last_drawer_badge = has_badge
            self.btn_drawer.setText("")
            self.btn_drawer.setIcon(
                make_icon("drawer", 15, "#ffe3a8" if has_badge else "#c9e2de", badge_dot=has_badge)
            )
            self.btn_drawer.setProperty("hasBadge", has_badge)
            self.btn_drawer.style().unpolish(self.btn_drawer)
            self.btn_drawer.style().polish(self.btn_drawer)
        self.btn_drawer.setToolTip(
            f"История, таймер и напоминания (новых: {unread})" if has_badge else "История, таймер и напоминания"
        )

        # Circular PTT button in bottom capsule (monochrome vector mic / stop)
        ptt_active = vs.mic == Mic.COMMAND
        if ptt_active != self._ptt_active:
            self._ptt_active = ptt_active
            self.btn_ptt.setText("")
            self.btn_ptt.setIcon(
                make_icon("stop", 14, "#ffffff") if ptt_active else make_icon("mic", 16, "#051916")
            )
            self.btn_ptt.setProperty("pttActive", ptt_active)
            self.btn_ptt.setToolTip(
                "Остановить голосовой ввод (Ctrl+Space)"
                if ptt_active
                else "Разовый голосовой ввод (Ctrl+Space)"
            )
            self.btn_ptt.style().unpolish(self.btn_ptt)
            self.btn_ptt.style().polish(self.btn_ptt)

        # Independent Recording indicator
        self.rec_bar.setVisible(state.recording_active)
        if state.recording_active:
            mm, ss = divmod(state.recording_seconds, 60)
            prefix = "● Идёт запись" if state.is_production else "● Имитация записи"
            self.rec_label.setText(f"{prefix} · {mm:02d}:{ss:02d}")
        if self._production_mode and "reminders" in self._nav_buttons:
            self._nav_buttons["reminders"].setText(f"Напоминания · {unread}" if unread else "Напоминания")

        # Persistent mic warning banner (R40 635f185b)
        warn = format_voice_warning(vs)
        self.warning_banner.setVisible(bool(warn))
        self.warning_label.setText(warn)

        # Sync command draft & contextual placeholder
        if vs.mic == Mic.OFF:
            ph = "Скажите или напишите команду…"
        else:
            ph = format_placeholder(vs, state.voice_allowed)
        if self.cmd_input.placeholderText() != ph:
            self.cmd_input.setPlaceholderText(ph)
        if self.cmd_input.text() != state.draft_text:
            self.cmd_input.setText(state.draft_text)

        # Inline waiting bar for long background operations
        waiting_text = str(getattr(state, "waiting_label", "") or "").strip()
        waiting_cancel = bool(getattr(state, "waiting_cancellable", False))
        self.waiting_bar.setVisible(bool(waiting_text))
        if waiting_text:
            self.waiting_label_widget.setText(waiting_text)
            self.btn_cancel_background.setVisible(waiting_cancel)
            self.btn_cancel_background.setEnabled(waiting_cancel)
        else:
            self.waiting_label_widget.setText("")
            self.btn_cancel_background.setVisible(False)
            self.btn_cancel_background.setEnabled(False)

        # Clarification card (rebuild option buttons only when clarification changes; detach old immediately!)
        clar = state.pending_clarification if not state.has_active_decision() else None
        self.clarify_card.setVisible(clar is not None)
        clar_key = (clar.nonce, clar.prompt, clar.options) if clar is not None else None
        if clar_key != self._rendered_clarify_key:
            self._rendered_clarify_key = clar_key
            while self.clarify_opts_layout.count():
                item = self.clarify_opts_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            if clar is not None:
                self.clarify_prompt.setText(clar.prompt)
                btns_c: list[QPushButton] = []
                for label, val in clar.options:
                    btn = QPushButton(label, self.clarify_opts_box)
                    btn.setObjectName("PrimaryBtn")
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.setStyleSheet("padding: 5px 12px;")
                    btn.clicked.connect(lambda _c=False, v=val, uid=clar.nonce: self.clarify_option_requested.emit(v, uid))
                    btns_c.append(btn)
                if btns_c:
                    avail_w = 590
                    sp = self.clarify_opts_layout.spacing()
                    hints = [b.sizeHint().width() for b in btns_c]
                    if sum(hints) + sp * max(0, len(btns_c) - 1) <= avail_w:
                        cols = len(btns_c)
                    elif max(hints) * 3 + sp * 2 <= avail_w:
                        cols = 3
                    elif max(hints) * 2 + sp <= avail_w:
                        cols = 2
                    else:
                        cols = 1
                    for idx_b, btn in enumerate(btns_c):
                        self.clarify_opts_layout.addWidget(btn, idx_b // cols, idx_b % cols)
        if clar is not None:
            self.clarify_hint.setText(clar.hint or "Ответьте на уточнение или сбросьте вопрос без запуска.")
            self.clarify_hint.setVisible(True)
        else:
            self.clarify_hint.setText("")
            self.clarify_hint.setVisible(False)

        # Host Decision card (preserve target_view scroll position while SAME decision stays active!)
        dec = state.pending_decision if state.has_active_decision() else None
        self.decision_card.setVisible(dec is not None)
        if dec is not None:
            full_text = format_decision_target_text(dec.action_label, dec.target_full)
            dec_key = (dec.nonce, dec.action_label, dec.target_full)
            if dec_key != self._rendered_decision_key or self.target_view.toPlainText() != full_text:
                self._rendered_decision_key = dec_key
                self.target_view.setPlainText(full_text)
            bar = self.target_view.verticalScrollBar()
            vp_ready = self.target_view.viewport() is not None and self.target_view.viewport().width() > 160
            long_target = len(dec.target_full) > 90 or (vp_ready and bar is not None and bar.maximum() > 0)
            self.tail_chip.setVisible(long_target)
            if long_target:
                self.tail_chip.setText(
                    f"Полная длина цели: {len(dec.target_full)} симв. (прокрутите поле выше для сверки) · "
                    f"окончание: «…{dec.target_full[-40:]}»"
                )
            self.params_label.setText(humanize_seconds_text(dec.params_text))
            self.btn_approve.setEnabled(not dec.resolved)
            self.btn_reject.setEnabled(not dec.resolved)
            self.btn_edit_in_input.setVisible(True)
            self.btn_edit_in_input.setEnabled(not dec.resolved)
            self.blocked_notice.setVisible(bool(state.blocked_second_request))
            if state.blocked_second_request:
                short_req = state.blocked_second_request[:72]
                if len(state.blocked_second_request) > 72:
                    short_req += "…"
                self.blocked_label.setText(
                    f"Второй запрос «{short_req}» не отправлен: сначала завершите или отмените текущее решение. "
                    "Черновик в строке ввода сохранён."
                )
        else:
            self._rendered_decision_key = None
            self.btn_approve.setEnabled(False)
            self.btn_reject.setEnabled(False)
            self.btn_edit_in_input.setVisible(False)
            self.btn_edit_in_input.setEnabled(False)
            self.blocked_notice.setVisible(False)

        # Inline dictation preview card (never clobber user edits on 40 ms ticks!)
        dict_item = getattr(state, "pending_dictation", None)
        self.dictation_card.setVisible(dict_item is not None)
        if dict_item is not None:
            uid = str(getattr(dict_item, "uid", "") or "")
            skill = str(getattr(dict_item, "skill", "") or "")
            action_label = str(getattr(dict_item, "action_label", "") or "Предпросмотр диктовки")
            draft_text = str(getattr(dict_item, "draft_text", "") or "")
            is_append = skill == "APPEND_DRAFT"
            if uid != self._dictation_uid or skill != self._dictation_skill:
                self._dictation_uid = uid
                self._dictation_skill = skill
                self.dictation_edit.setText(draft_text if is_append else action_label)
            self.dictation_title.setText(
                "Предпросмотр диктовки" if is_append else f"Предпросмотр диктовки · {action_label}"
            )
            self.dictation_edit.setEnabled(is_append)
            self.btn_dictation_insert.setText("Вставить" if is_append else "Выполнить")
            self.btn_dictation_insert.setEnabled(bool(uid))
            self.btn_dictation_cancel.setEnabled(bool(uid))
        else:
            self._dictation_uid = ""
            self._dictation_skill = ""
            self.btn_dictation_insert.setEnabled(False)
            self.btn_dictation_cancel.setEnabled(False)

        # Diagnostics technical details (only in staged lab placeholder)
        if self.diag_view is not None:
            diag_lines = [
                f"VoiceState: core={vs.core.value}, mic={vs.mic.value}, input_release_unconfirmed={vs.input_release_unconfirmed}",
                f"Голосовое дежурство разрешено: {state.voice_allowed}",
                f"Имитация записи (лабораторный UI): active={state.recording_active}, allowed={state.recording_allowed}",
                f"Последняя операция: {state.last_diagnostic_summary or '—'}",
            ]
            if dec is not None:
                diag_lines.append(f"Активное решение: skill={dec.skill}, code={dec.code}, until={int(dec.until)}")
            if clar is not None:
                diag_lines.append(f"Активное уточнение: code={clar.code}, until={int(clar.until)}")
            diag_txt = "\n".join(diag_lines)
            if self.diag_view.toPlainText() != diag_txt:
                self.diag_view.setPlainText(diag_txt)

        # Latest result & immutable journal compatibility mirrors
        res_txt = (
            f"Запрос: {state.last_user_text}\nОтвет: {state.last_result_text}"
            if state.last_user_text
            else state.last_result_text
        )
        if self.last_result_view.toPlainText() != res_txt:
            self.last_result_view.setPlainText(res_txt)

        # Inline voice suggestion bar (DRAFT / CORRECTION / DISAGREEMENT) in Active Attention Zone
        sug = getattr(state, "voice_suggestion", None)
        show_sug = (
            sug is not None
            and not state.has_active_decision()
            and state.pending_clarification is None
        )
        self.suggestion_bar.setVisible(show_sug)
        if show_sug and sug is not None:
            rec_txt = str(getattr(sug, "recognized", "") or "").strip()
            sug_txt = str(getattr(sug, "suggestion", "") or "").strip()
            can_teach = bool(getattr(sug, "can_teach", False))
            if rec_txt and sug_txt:
                self.suggestion_label.setText(
                    f"Распознано: «{rec_txt}» · Возможно, вы имели в виду: «{sug_txt}»"
                )
            elif sug_txt:
                self.suggestion_label.setText(f"Возможный вариант команды: «{sug_txt}»")
            elif rec_txt:
                self.suggestion_label.setText(f"Распознано: «{rec_txt}» — команда не определена точно.")
            else:
                self.suggestion_label.setText("Команда не распознана точно.")
            self.btn_suggestion_run.setVisible(bool(sug_txt))
            self.btn_suggestion_run.setEnabled(bool(sug_txt))
            self.btn_suggestion_edit.setVisible(True)
            self.btn_suggestion_edit.setEnabled(True)
            self.btn_suggestion_teach.setVisible(can_teach)
            self.btn_suggestion_teach.setEnabled(can_teach)
        else:
            self.suggestion_label.setText("")
            self.btn_suggestion_run.setVisible(False)
            self.btn_suggestion_teach.setVisible(False)

        # Toggle Active Attention Zone only when at least one active card is visible
        any_attention = (
            bool(waiting_text)
            or (clar is not None)
            or (dec is not None)
            or (dict_item is not None)
            or show_sug
        )
        compact_orb_attention = (dec is not None) or (clar is not None) or (dict_item is not None)
        self._apply_height_adaptation(
            any_attention=any_attention,
            compact_orb_attention=compact_orb_attention,
        )
        self.attention_zone.setVisible(any_attention)
        att_sig = (
            any_attention,
            waiting_text,
            waiting_cancel,
            clar_key,
            dec.nonce if dec is not None else None,
            bool(state.blocked_second_request) if dec is not None else False,
            bool(self.tail_chip.isVisible()) if dec is not None else False,
            dict_item.uid if dict_item is not None else None,
            show_sug,
            self.suggestion_label.text() if show_sug else "",
        )
        if att_sig != self._rendered_attention_sig:
            self._rendered_attention_sig = att_sig
            self.attention_zone.updateGeometry()

        # Rebuild Spotlight Dialogue cards ONLY when journal entries actually change (zero 40ms flicker!)
        self._rebuild_feed_cards(state)
        show_welcome = (
            len(state.journal) == 0
            and vs.core not in (Core.WAKING, Core.RECEIVING, Core.PROCESSING, Core.CONFIRMING)
            and not any_attention
        )
        if self.welcome_card.isVisible() != show_welcome:
            self.welcome_card.setVisible(show_welcome)
            self.feed_scroll.updateGeometry()

        # Tier 1 inline quick actions (strictly centered pills beneath the Spotlight reply!)
        raw_actions = list(getattr(state, "quick_actions", None) or ())
        qa_pairs = [(str(a.action_id), str(a.label)) for a in raw_actions]
        if unread > 0 and not any(aid == "ack_due" for aid, _lbl in qa_pairs):
            qa_pairs.insert(0, ("ack_due", "Понятно"))
        qa_key = tuple(qa_pairs)
        qa_changed = qa_key != self._rendered_quick_actions_key
        if qa_changed:
            self._rendered_quick_actions_key = qa_key
            self.quick_action_buttons.clear()
            while self.quick_actions_layout.count():
                item = self.quick_actions_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            if qa_key:
                self.quick_actions_layout.addStretch(1)
                for aid, label in qa_key:
                    btn = QPushButton(label, self.quick_actions_bar)
                    btn.setObjectName("StageQuickActionBtn")
                    btn.setCursor(Qt.PointingHandCursor)
                    ico_kind = _QUICK_ACTION_ICONS.get(aid)
                    if ico_kind:
                        btn.setIconSize(QSize(13, 13))
                        btn.setIcon(make_icon(ico_kind, 13, "#cde7e2"))
                    btn.clicked.connect(lambda _c=False, a=aid: self.quick_action_requested.emit(a))
                    self.quick_actions_layout.addWidget(btn)
                    self.quick_action_buttons[aid] = btn
                self.quick_actions_layout.addStretch(1)
        want_qa_vis = bool(qa_key) and dec is None
        vis_changed = self.quick_actions_bar.isVisible() != want_qa_vis
        self.quick_actions_bar.setVisible(want_qa_vis)
        if (qa_changed or vis_changed) and not self.feed_cards:
            self._sync_spotlight_feed_geometry()

        show_teach = (
            state.teachable_phrase is not None
            and not state.has_active_decision()
            and state.pending_clarification is None
            and not show_sug
        )
        self.teach_bar.setVisible(show_teach)
        if show_teach and state.teachable_phrase is not None:
            ph_txt = state.teachable_phrase[0]
            self.teach_label.setText(
                f"Фраза «{ph_txt}» не распознана как команда — привяжите её к действию:"
            )
        if self.feed_cards:
            top_card = self.feed_cards[0]
            top_detail = top_card.findChild(QLabel, "FeedDetail")
            if top_detail is not None and state.journal:
                raw_det = state.journal[0].detail
                if dec is not None:
                    headline = str(state.last_result_text or "").strip().splitlines()[0] if state.last_result_text else ""
                    want_det = headline or f"{dec.action_label}?"
                elif clar is not None and clar.code != "reminders_speak":
                    first_ln = str(clar.prompt or "").strip().splitlines()[0] if clar.prompt else ""
                    want_det = first_ln or raw_det
                else:
                    want_det = raw_det
                if top_detail.text() != want_det:
                    top_detail.setText(want_det)
            self._sync_spotlight_feed_geometry()

        self.journal_count.setText(f"Записей: {len(state.journal)}")
        journal_txt = "\n\n".join(
            f"[{e.timestamp}] {e.command} — {e.status}\n{e.detail}" for e in state.journal
        )
        if self.journal_view.toPlainText() != journal_txt:
            self.journal_view.setPlainText(journal_txt)

        # Sync live timer pill and StageDrawer
        self.apply_stage_live_data(state)
        self.drawer.apply_state(state)
        if self._current_page == "commands" and self.isVisible():
            self._cmd_page_layout.activate()
            self._sync_orb_center_repaint()

    def _rebuild_feed_cards(self, state: UIState) -> None:
        journal_sig = tuple(
            (
                e.timestamp,
                e.command,
                e.status,
                e.tone,
                e.detail,
                getattr(e, "source", "text"),
                getattr(e, "subtitle", ""),
            )
            for e in state.journal
        )
        if journal_sig == self._rendered_journal_sig:
            return
        self._rendered_journal_sig = journal_sig

        # Detach persistent bars BEFORE deleting old FeedCard frames
        self.quick_actions_bar.hide()
        self.teach_bar.hide()
        self.quick_actions_bar.setParent(self.command_feed)
        self.teach_bar.setParent(self.command_feed)

        self.feed_cards.clear()
        while self._cards_layout.count():
            item = self._cards_layout.takeAt(0)
            w = item.widget()
            if w is not None and w is not self.quick_actions_bar and w is not self.teach_bar:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        has_entries = len(state.journal) > 0
        self.welcome_card.setVisible(not has_entries)

        if has_entries:
            for idx, entry in enumerate(state.journal):
                card = QFrame(self.command_feed)
                card.setObjectName("FeedCard")
                cl = QVBoxLayout(card)
                low_card = self._is_low_height()
                cl.setContentsMargins(8, 1 if low_card else 2, 8, 2 if low_card else 4)
                cl.setSpacing(3 if low_card else 5)

                # Centered muted request quote + delicate semantic status badge (zero emoji!)
                top_row = QHBoxLayout()
                top_row.setContentsMargins(0, 0, 0, 0)
                top_row.setSpacing(8)
                src = getattr(entry, "source", "text")
                cmd_text = f"«{entry.command}»"
                cmd_lbl = QLabel(cmd_text, card)
                cmd_lbl.setObjectName("FeedCommand")
                cmd_lbl.setProperty("source", src)
                cmd_lbl.setTextFormat(Qt.PlainText)
                cmd_lbl.setAlignment(Qt.AlignCenter)
                cmd_need_w = cmd_lbl.fontMetrics().horizontalAdvance(cmd_text) + 10
                if cmd_need_w > 460:
                    cmd_lbl.setWordWrap(True)
                    cmd_lbl.setFixedWidth(460)
                else:
                    cmd_lbl.setWordWrap(False)
                cmd_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)

                tone = entry.tone if entry.tone in ("ok", "warn", "err") else "ok"
                badge = QLabel(entry.status, card)
                badge.setObjectName("FeedBadge")
                badge.setTextFormat(Qt.PlainText)
                badge.setProperty("tone", tone)

                top_row.addStretch(1)
                top_row.addWidget(cmd_lbl, 0, Qt.AlignVCenter)
                top_row.addWidget(badge, 0, Qt.AlignVCenter)
                top_row.addStretch(1)

                # Large crisp centered assistant reply in focus
                detail_lbl = QLabel(entry.detail, card)
                detail_lbl.setObjectName("FeedDetail")
                detail_lbl.setTextFormat(Qt.PlainText)
                detail_lbl.setAlignment(Qt.AlignCenter)
                detail_lbl.setWordWrap(True)
                detail_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                detail_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)

                cl.addLayout(top_row)
                cl.addWidget(detail_lbl)

                sub_text = str(getattr(entry, "subtitle", "") or "").strip()
                if sub_text:
                    sub_row = QHBoxLayout()
                    sub_row.setContentsMargins(0, 1, 0, 0)
                    sub_row.setSpacing(0)
                    sub_lbl = QLabel(sub_text, card)
                    sub_lbl.setObjectName("FeedMediaSubtitle")
                    sub_lbl.setTextFormat(Qt.PlainText)
                    sub_lbl.setAlignment(Qt.AlignCenter)
                    sub_need_w = sub_lbl.fontMetrics().horizontalAdvance(sub_text) + 30
                    if sub_need_w > 540:
                        sub_lbl.setWordWrap(True)
                        sub_lbl.setFixedWidth(540)
                    else:
                        sub_lbl.setWordWrap(False)
                    sub_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
                    sub_row.addStretch(1)
                    sub_row.addWidget(sub_lbl)
                    sub_row.addStretch(1)
                    cl.addLayout(sub_row)

                self._cards_layout.addWidget(card)
                # Spotlight invariant: ONLY the newest reply (idx == 0) is visible on Core Stage!
                card.setVisible(idx == 0)
                self.feed_cards.append(card)

            top_card = self.feed_cards[0]
            top_lay = top_card.layout()
            self.quick_actions_bar.setParent(top_card)
            self.teach_bar.setParent(top_card)
            top_lay.addWidget(self.quick_actions_bar)
            top_lay.addWidget(self.teach_bar)
            self.feed_scroll.verticalScrollBar().setValue(0)
        else:
            self.quick_actions_bar.setParent(self.command_feed)
            self.teach_bar.setParent(self.command_feed)
            self._cards_layout.addWidget(self.quick_actions_bar)
            self._cards_layout.addWidget(self.teach_bar)
        self._sync_spotlight_feed_geometry()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            if self.decision_card.isVisible() and self.btn_reject.isEnabled():
                self.reject_requested.emit(self.card_id)
                event.accept()
                return
            if self.drawer.isVisible() and not self.decision_card.isVisible() and not self.clarify_card.isVisible():
                self.set_drawer_open(False)
                event.accept()
                return
        super().keyPressEvent(event)
