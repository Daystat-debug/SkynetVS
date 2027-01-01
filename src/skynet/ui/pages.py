"""Real production Desktop 3.2 / UI 2.0 pages wired to a single Desktop/Host/Console owner.

No mock timers, no synthetic VoiceState, no verification imports, zero modal dialogs,
and zero duplicate SQLite writers or background listeners.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import threading
import time
from typing import Callable

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QProcess,
    QRect,
    QRectF,
    QSize,
    QTimer,
    QVariantAnimation,
    Qt,
    Signal,
)
from PySide6.QtGui import QActionGroup, QColor, QFontMetrics, QImage, QKeySequence, QPainter, QPainterPath, QPen, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyleOptionButton,
    QStyledItemDelegate,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from skynet import output as audio_output
from skynet import recording
from skynet import win32
from skynet.chat import (
    ARCHIVE,
    DRAFT,
    IMPLEMENTATION,
    SNAPSHOT,
    TIMEOUT_MS,
    VERSION as CHAT_VERSION,
    ChatSessionState,
    describe as chat_describe,
    feed_core_payload,
    format_unsent_preview,
    merge_unsent,
    old_dialogs,
    start_core_request,
    swap_unsent,
    validate_message,
    saved_core_details,
    verify_core_record,
)
from skynet.clockwork import Reader as TimerReader
from skynet.indication import Mic, VoiceState
from skynet.knowledge import APPS, PHRASE_ACTIONS, PHRASE_READS, phrase_key, phrase_label
from skynet.pack_ui import PackView
from skynet.sound import input_devices
from skynet.lab_release import VERSION as LAB_RELEASE_VERSION
from .compact import MicLevelMeter
from .icons import make_icon
from .state import CORE_LABELS, MIC_LABELS, UIState, format_voice_warning
from .theme import DESKTOP_QSS, apply_pointing_hand_cursors, install_ru_context_menu_tree, style_dark_menu

_ORIG_QPROCESS_START = QProcess.start
_SIDEBAR_SUBTITLE_ROLE = Qt.UserRole + 21
_SIDEBAR_ARCHIVE_ROLE = Qt.UserRole + 22
_SIDEBAR_SEARCH_ROLE = Qt.UserRole + 23

_COMBO_POPUP_QSS = (
    DESKTOP_QSS
    + "\nQFrame { background: transparent; border: none; }\n"
    + "QAbstractItemView { background: transparent; border: none; outline: 0px; padding: 2px 4px; }"
)


class _ComboPopupBackdropFilter(QObject):
    """Draws a crisp translucent rounded dark-glass backdrop on QComboBoxPrivateContainer across all Qt styles."""

    CORNER_RADIUS = 10.0

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Paint and isinstance(watched, QWidget):
            w, h = float(watched.width()), float(watched.height())
            if w > 2.0 and h > 2.0:
                rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
                path = QPainterPath()
                path.addRoundedRect(rect, self.CORNER_RADIUS, self.CORNER_RADIUS)
                with QPainter(watched) as p:
                    p.setRenderHint(QPainter.Antialiasing, True)
                    p.setPen(QPen(QColor(136, 196, 188, 96), 1.1))
                    p.setBrush(QColor(12, 21, 32, 250))
                    p.drawPath(path)
                return True
        return super().eventFilter(watched, event)

_FENCE_SPLIT_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n(.*?)```", re.DOTALL)
_UNCLOSED_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n(.*)$", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_MD_RE = re.compile(r"\*\*(.+?)\*\*")
_HEADING_MD_RE = re.compile(r"^\s*#{1,4}\s+(.+)$")
_BULLET_MD_RE = re.compile(r"^(\s*)[-*]\s+(.+)$")


def _render_code_block_html(lang: str, code_raw: str) -> str:
    escaped = html.escape(code_raw.rstrip("\n"), quote=False)
    rendered_lines: list[str] = []
    for ln in escaped.split("\n"):
        lead = len(ln) - len(ln.lstrip(" "))
        if lead > 0:
            ln = ("&nbsp;" * lead) + ln[lead:]
        rendered_lines.append(ln.replace("\t", "&nbsp;&nbsp;&nbsp;&nbsp;"))
    body = "<br>".join(rendered_lines)
    hdr = ""
    clean_lang = html.escape(str(lang or "").strip(), quote=False)
    if clean_lang:
        hdr = (
            f'<span style="color:#78a8a0;font-size:10px;'
            f'font-family:\'Segoe UI\',sans-serif;">{clean_lang}</span><br>'
        )
    return (
        '<div style="background-color:#060c13;color:#d8f5ef;'
        "font-family:'Cascadia Mono','Consolas',monospace;font-size:11.5px;"
        f'padding:7px 9px;margin:5px 0;">{hdr}{body}</div>'
    )


def _render_prose_md_html(text: str) -> str:
    escaped = html.escape(text, quote=False)
    out_lines: list[str] = []
    for raw_ln in escaped.split("\n"):
        # Protect inline code spans before bold/heading replacements
        placeholders: list[str] = []

        def _stash_code(m: re.Match) -> str:
            idx = len(placeholders)
            code_span = (
                '<span style="background-color:#112334;color:#98f6e5;'
                "font-family:'Cascadia Mono','Consolas',monospace;font-size:11.5px;\">"
                f"&nbsp;{m.group(1)}&nbsp;</span>"
            )
            placeholders.append(code_span)
            return f"\x00CODE{idx}\x00"

        ln = _INLINE_CODE_RE.sub(_stash_code, raw_ln)
        m_h = _HEADING_MD_RE.match(ln)
        if m_h:
            inner = _BOLD_MD_RE.sub(r'<b style="color:#f5fdfc;">\1</b>', m_h.group(1).strip())
            ln = f'<b style="color:#8df5e5;font-size:13px;">{inner}</b>'
        else:
            m_b = _BULLET_MD_RE.match(ln)
            if m_b:
                indent = "&nbsp;&nbsp;" if len(m_b.group(1)) >= 2 else ""
                body_b = _BOLD_MD_RE.sub(r'<b style="color:#f5fdfc;">\1</b>', m_b.group(2))
                ln = f"{indent}• {body_b}"
            else:
                ln = _BOLD_MD_RE.sub(r'<b style="color:#f5fdfc;">\1</b>', ln)
        for idx, snippet in enumerate(placeholders):
            ln = ln.replace(f"\x00CODE{idx}\x00", snippet)
        out_lines.append(ln)
    return "<br>".join(out_lines)


def render_chat_markdown_html_v2(raw_text: str) -> str:
    """Safe deterministic Markdown-to-RichText HTML converter for Cognitive Core v2 chat bubbles.

    Escapes all HTML first (zero injection / zero eaten <tags>), renders soft-wrapping dark code blocks,
    inline code, bold, headings, and bullets cleanly with 0 horizontal clipping even at 680x520.
    """
    from skynet.nlu.cognitive_core_v2 import strip_assistant_self_prefix_v2

    s = strip_assistant_self_prefix_v2(str(raw_text or "")).replace("\r\n", "\n").replace("\r", "\n")
    parts: list[str] = []
    pos = 0
    for m in _FENCE_SPLIT_RE.finditer(s):
        before = s[pos : m.start()]
        if before.strip():
            parts.append(_render_prose_md_html(before.strip("\n")))
        parts.append(_render_code_block_html(m.group(1), m.group(2)))
        pos = m.end()
    tail = s[pos:]
    if tail:
        m_open = _UNCLOSED_FENCE_RE.search(tail)
        if m_open:
            before_open = tail[: m_open.start()]
            if before_open.strip():
                parts.append(_render_prose_md_html(before_open.strip("\n")))
            parts.append(_render_code_block_html(m_open.group(1), m_open.group(2)))
        elif tail.strip() or not parts:
            parts.append(_render_prose_md_html(tail.strip("\n") if parts else tail))
    inner = "".join(parts)
    return f'<div style="color:#eaf4f2;font-size:12.5px;line-height:138%;">{inner}</div>'


APP_VERSION = f"SkynetVS Desktop {LAB_RELEASE_VERSION} Lab"


def _preflight_busy_reason(desktop) -> str | None:
    """Block slot switching, update installation, or profile restart while active operations are running."""
    if desktop.worker or desktop.stopping() or desktop.standby:
        return "Сначала завершите голосовой ввод/озвучивание и отключите дежурный режим микрофона."
    if desktop.host.pending:
        return "Сначала примите или отмените активное решение либо уточняющий вопрос."
    if desktop.host.dictating():
        return "Сначала выключите режим диктовки."
    rec = desktop.port.recorder
    if rec.proc or desktop.starting_capture() or desktop.port.finalizing or rec.closing:
        return "Сначала остановите и завершите запись экрана или аудио."
    if desktop.port.background:
        return "Дождитесь завершения фоновой операции Windows."
    shell = getattr(desktop, "modern_shell", None)
    if getattr(desktop.pack, "job", None) is not None or (
        shell is not None and getattr(shell.settings_page.pack_view, "job", None) is not None
    ):
        return "Дождитесь завершения загрузки или проверки модели речи Vosk."
    if (shell is not None and getattr(shell.chat_page, "active", None) is not None) or (
        getattr(desktop, "chat", None) is not None and getattr(desktop.chat, "active", None) is not None
    ):
        return "Дождитесь завершения ответа Core 0.53 или отмените активный запрос в чате."
    return None


def _card(parent: QWidget, *, spacing: int = 8) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame(parent)
    frame.setObjectName("PanelCard")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(spacing)
    return frame, lay


class _WheelSafeComboBox(QComboBox):
    """QComboBox ignoring wheel events when closed and rendering a crisp vector chevron down."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self._style_popup_container()

    def _style_popup_container(self) -> None:
        view = self.view()
        pop = view.window() if view is not None else None
        if pop is None or pop is self.window():
            return
        if not bool(pop.property("_sv_popup_styled")):
            pop.setProperty("_sv_popup_styled", True)
            pop.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            pop.setAttribute(Qt.WA_TranslucentBackground, True)
            pop.setAttribute(Qt.WA_StyledBackground, True)
            if isinstance(pop, QFrame):
                pop.setFrameShape(QFrame.NoFrame)
            pop.setStyleSheet(_COMBO_POPUP_QSS)
            backdrop = _ComboPopupBackdropFilter(pop)
            pop.installEventFilter(backdrop)
            pop._sv_backdrop_filter = backdrop  # type: ignore[attr-defined]
            if view is not None and view.viewport() is not None:
                view.viewport().setAutoFillBackground(False)

    def showPopup(self) -> None:
        self._style_popup_container()
        super().showPopup()

    def minimumSizeHint(self) -> QSize:
        msh = super().minimumSizeHint()
        sh = super().sizeHint()
        return QSize(msh.width(), max(msh.height(), sh.height()))

    def wheelEvent(self, event) -> None:
        event.ignore()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        w, h = float(self.width()), float(self.height())
        if w < 28.0 or h < 14.0:
            return
        cx = w - 13.5
        cy = h * 0.5
        col = QColor("#9ec4be" if self.isEnabled() else "#556866")
        pen = QPen(col, 1.75)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        path = QPainterPath()
        path.moveTo(cx - 4.0, cy - 1.8)
        path.lineTo(cx, cy + 2.3)
        path.lineTo(cx + 4.0, cy - 1.8)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)


class _ThemedCheckBox(QCheckBox):
    """Modern smooth 36x20 px capsule toggle switch inheriting QCheckBox for full API compatibility."""

    TRACK_W = 36
    TRACK_H = 20
    GAP = 8

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._knob_pos: float = 1.0 if self.isChecked() else 0.0
        self._hovered: bool = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_val)
        self.toggled.connect(self._on_checked_changed)

    def _on_anim_val(self, val) -> None:
        self._knob_pos = max(0.0, min(1.0, float(val)))
        self.update()

    def _on_checked_changed(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        self._anim.stop()
        if self.isVisible():
            self._anim.setStartValue(self._knob_pos)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._knob_pos = target
            self.update()

    def checkStateSet(self) -> None:
        super().checkStateSet()
        target = 1.0 if self.isChecked() else 0.0
        if not self.isVisible():
            self._anim.stop()
            self._knob_pos = target

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        txt = self.text()
        h = max(self.TRACK_H + 4, fm.height() + 4)
        w = self.TRACK_W + (self.GAP + fm.horizontalAdvance(txt) + 6 if txt else 4)
        return QSize(w, h)

    def minimumSizeHint(self) -> QSize:
        fm = self.fontMetrics()
        txt = self.text()
        h = max(self.TRACK_H + 4, fm.height() + 4)
        if not txt:
            return QSize(self.TRACK_W + 4, h)
        w = self.TRACK_W + self.GAP + min(fm.horizontalAdvance(txt) + 6, 160)
        return QSize(w, h)

    def paintEvent(self, event) -> None:
        h = float(self.height())
        w = float(self.width())
        ty = max(1.0, (h - float(self.TRACK_H)) * 0.5)
        track_rect = QRectF(0.5, ty, float(self.TRACK_W), float(self.TRACK_H))
        pos = self._knob_pos if self._anim.state() == QVariantAnimation.Running else (1.0 if self.isChecked() else 0.0)
        enabled = self.isEnabled()

        if not enabled:
            track_fill = QColor("#151f28" if self.isChecked() else "#0a1119")
            track_border = QColor("#293840" if self.isChecked() else "#223438")
            knob_fill = QColor("#57686c")
            text_col = QColor("#5d706e")
        else:
            if pos >= 0.5:
                track_fill = QColor("#32cdb3" if self._hovered else "#22b89e")
                track_border = QColor("#74f5df" if self._hovered else "#4ae0c6")
                knob_fill = QColor("#ffffff")
            else:
                track_fill = QColor("#16283a" if self._hovered else "#0f1b28")
                track_border = QColor("#5eead4" if self._hovered else "#3e6e73")
                knob_fill = QColor("#c9e4df" if self._hovered else "#8fb0ac")
            text_col = QColor("#eff9f7" if self._hovered else "#dcebe8")

        knob_d = 14.0
        knob_x = 3.5 + (float(self.TRACK_W) - knob_d - 6.0) * pos
        knob_y = ty + (float(self.TRACK_H) - knob_d) * 0.5

        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(QPen(track_border, 1.25))
            p.setBrush(track_fill)
            p.drawRoundedRect(track_rect, float(self.TRACK_H) * 0.5, float(self.TRACK_H) * 0.5)

            p.setPen(Qt.NoPen)
            p.setBrush(knob_fill)
            p.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))

            txt = self.text()
            if txt:
                tx = self.TRACK_W + self.GAP
                avail_w = max(8, int(w) - tx - 2)
                fm = self.fontMetrics()
                drawn = fm.elidedText(txt, Qt.ElideRight, avail_w)
                p.setPen(text_col)
                p.setFont(self.font())
                p.drawText(QRect(tx, 0, avail_w, int(h)), Qt.AlignLeft | Qt.AlignVCenter, drawn)


class _WheelSafeSlider(QSlider):
    """Vector-rendered antialiased slider ignoring wheel events so QScrollArea scrolls cleanly."""

    TRACK_H = 6
    KNOB_D = 16
    PAD_X = 9

    def __init__(self, orientation=Qt.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setMinimumHeight(22)
        self._hovered = False
        self._dragging = False

    def sizeHint(self) -> QSize:
        sh = super().sizeHint()
        return QSize(max(120, sh.width()), max(22, sh.height()))

    def minimumSizeHint(self) -> QSize:
        sh = super().minimumSizeHint()
        return QSize(max(60, sh.width()), max(22, sh.height()))

    def wheelEvent(self, event) -> None:
        event.ignore()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def _value_for_pos(self, x: float) -> int:
        pad = float(self.PAD_X)
        usable = max(1.0, float(self.width()) - 2.0 * pad)
        ratio = max(0.0, min(1.0, (float(x) - pad) / usable))
        if self.invertedAppearance():
            ratio = 1.0 - ratio
        lo, hi = self.minimum(), self.maximum()
        return int(round(lo + ratio * (hi - lo)))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.isEnabled():
            self._dragging = True
            self.setSliderDown(True)
            val = self._value_for_pos(event.position().x())
            self.setSliderPosition(val)
            self.setValue(val)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and (event.buttons() & Qt.LeftButton) and self.isEnabled():
            val = self._value_for_pos(event.position().x())
            self.setSliderPosition(val)
            self.setValue(val)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.LeftButton:
            self._dragging = False
            self.setSliderDown(False)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        w = float(self.width())
        h = float(self.height())
        pad = float(self.PAD_X)
        track_w = max(2.0, w - 2.0 * pad)
        track_h = float(self.TRACK_H)
        ty = (h - track_h) * 0.5
        rad = track_h * 0.5

        lo, hi = self.minimum(), self.maximum()
        span = max(1, hi - lo)
        frac = max(0.0, min(1.0, float(self.value() - lo) / float(span)))
        if self.invertedAppearance():
            frac = 1.0 - frac
        knob_cx = pad + track_w * frac
        knob_cy = h * 0.5

        enabled = self.isEnabled()
        active = self._hovered or self._dragging
        if not enabled:
            groove_col = QColor(255, 255, 255, 14)
            fill_col = QColor("#1e504a")
            knob_fill = QColor("#78928e")
            knob_border = QColor("#2c5450")
        else:
            groove_col = QColor(255, 255, 255, 22)
            fill_col = QColor("#34cfb4" if active else "#22b89e")
            knob_fill = QColor("#ffffff" if active else "#ecfffc")
            knob_border = QColor("#58f0d8" if active else "#22b89e")

        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            # Rounded track background
            p.setPen(Qt.NoPen)
            p.setBrush(groove_col)
            p.drawRoundedRect(QRectF(pad, ty, track_w, track_h), rad, rad)

            # Filled left sub-page
            fill_w = max(0.0, knob_cx - pad)
            if fill_w > 0.5:
                p.setBrush(fill_col)
                p.drawRoundedRect(QRectF(pad, ty, max(track_h, fill_w), track_h), rad, rad)

            # Subtle hover/drag halo
            if enabled and active:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(88, 240, 216, 42))
                p.drawEllipse(QRectF(knob_cx - 9.5, knob_cy - 9.5, 19.0, 19.0))

            # Crisp 16 px diameter circular knob (14 px inner + 2 px stroke = 16 px)
            p.setPen(QPen(knob_border, 2.0))
            p.setBrush(knob_fill)
            inner_r = (float(self.KNOB_D) - 2.0) * 0.5
            p.drawEllipse(QRectF(knob_cx - inner_r, knob_cy - inner_r, inner_r * 2.0, inner_r * 2.0))


class _WheelSafeSpinBox(QSpinBox):
    """QSpinBox ignoring wheel events, styled as a clean centered capsule with zero native arrow buttons."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.setAlignment(Qt.AlignCenter)

    def wheelEvent(self, event) -> None:
        event.ignore()


def _build_spin_stepper(
    spin: _WheelSafeSpinBox,
    parent: QWidget,
) -> tuple[QWidget, QPushButton, QPushButton]:
    """Wrap a buttonless _WheelSafeSpinBox with crisp 26x26 vector minus/plus stepper buttons."""
    wrap = QWidget(parent)
    lay = QHBoxLayout(wrap)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    btn_minus = QPushButton("", wrap)
    btn_minus.setObjectName("StepperBtn")
    btn_minus.setFixedSize(26, 26)
    btn_minus.setIconSize(QSize(13, 13))
    btn_minus.setIcon(make_icon("minus", 13, "#cdeee8"))
    btn_minus.setCursor(Qt.PointingHandCursor)
    btn_minus.setAutoRepeat(True)
    btn_minus.setAccessibleName("Уменьшить значение")
    btn_minus.setToolTip("Уменьшить")
    btn_minus.clicked.connect(spin.stepDown)

    btn_plus = QPushButton("", wrap)
    btn_plus.setObjectName("StepperBtn")
    btn_plus.setFixedSize(26, 26)
    btn_plus.setIconSize(QSize(13, 13))
    btn_plus.setIcon(make_icon("plus", 13, "#cdeee8"))
    btn_plus.setCursor(Qt.PointingHandCursor)
    btn_plus.setAutoRepeat(True)
    btn_plus.setAccessibleName("Увеличить значение")
    btn_plus.setToolTip("Увеличить")
    btn_plus.clicked.connect(spin.stepUp)

    spin.setParent(wrap)
    lay.addWidget(btn_minus)
    lay.addWidget(spin)
    lay.addWidget(btn_plus)
    return wrap, btn_minus, btn_plus


class _CompactFlowLayout(QLayout):
    """Responsive vertically-centered flow layout preventing horizontal clipping on narrow cards."""

    def __init__(self, parent=None, *, margin_h: int = 0, margin_v: int = 0, h_spacing: int = 8, v_spacing: int = 6):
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
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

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
            w_obj = item.widget()
            if w_obj is not None and w_obj.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        avail_w = max(1, eff.width())
        rows: list[tuple[int, int, list[tuple[object, int, QSize]]]] = []
        x = eff.x()
        y = eff.y()
        line_h = 0
        cur_row: list[tuple[object, int, QSize]] = []
        for item in self._items:
            w_obj = item.widget()
            if w_obj is not None and w_obj.isHidden():
                continue
            hint = item.sizeHint()
            w = min(hint.width(), avail_w)
            sz = QSize(w, hint.height())
            if cur_row and (x + w > eff.right() + 1):
                rows.append((y, line_h, cur_row))
                x = eff.x()
                y = y + line_h + self._v_space
                line_h = 0
                cur_row = []
            cur_row.append((item, x, sz))
            x += w + self._h_space
            line_h = max(line_h, sz.height())
        if cur_row:
            rows.append((y, line_h, cur_row))
        if not test_only:
            for row_y, row_h, items in rows:
                for it, it_x, it_sz in items:
                    it_y = row_y + max(0, (row_h - it_sz.height()) // 2)
                    it.setGeometry(QRect(QPoint(it_x, it_y), it_sz))
        total_bottom = (rows[-1][0] + rows[-1][1]) if rows else eff.y()
        return (total_bottom - rect.y()) + m.bottom()


def _parse_timer_input(raw: str) -> str | None:
    """Convert shorthand or full Russian timer input into a Host SET_TIMER command."""
    text = " ".join(str(raw or "").strip().lower().replace("ё", "е").split())
    if not text or text.startswith("-") or re.fullmatch(r"0+", text):
        return None
    if text.startswith(("поставь таймер", "установи таймер", "запусти таймер")):
        return text
    if text.startswith("таймер на "):
        return "поставь " + text
    if re.fullmatch(r"[1-9]\d{0,4}", text):
        return f"поставь таймер на {text} минут"
    expanded = re.sub(r"(\d+)\s*(?:мин\.?|м\.?)(?=\s|$)", r"\1 минут", text)
    expanded = re.sub(r"(\d+)\s*(?:сек\.?|с\.?)(?=\s|$)", r"\1 секунд", expanded)
    expanded = re.sub(r"(\d+)\s*(?:ч\.?)(?=\s|$)", r"\1 часов", expanded)
    expanded = re.sub(r"(\d+)(час\w*|минут\w*|секунд\w*)(?=\s|$)", r"\1 \2", expanded)
    expanded = " ".join(expanded.split()).removesuffix(".")
    if expanded.startswith("на "):
        expanded = expanded[3:].strip()
    if not expanded:
        return None
    return f"поставь таймер на {expanded}"


class RemindersPage(QWidget):
    """Real durable reminders & timer inbox with UI 2.0 timer hero, quick creator, cards, and undo."""

    command_requested = Signal(str)
    decision_proposed = Signal(str, dict)
    state_refreshed = Signal()

    _QUICK_CHIPS = (
        ("15m", "Через 15 мин", "через 15 минут"),
        ("1h", "Через 1 час", "через 1 час"),
        ("tom9", "Завтра в 09:00", "завтра в 09:00"),
    )

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._rows = None
        self._visible_due_at_press: tuple | None = None
        self._replace_nonce: str | None = None
        self._last_deleted_reminder: dict | None = None
        self._last_submitted_source: str = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(scroll)
        body.setMinimumWidth(0)
        body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(7)

        head = QHBoxLayout()
        title = QLabel("Напоминания и таймер", body)
        title.setObjectName("PageTitle")
        self.summary_label = QLabel("Новых 0 · Запланировано 0 · Прочитано 0", body)
        self.summary_label.setObjectName("MutedNote")
        head.addWidget(title, 1)
        head.addWidget(self.summary_label)
        root.addLayout(head)

        # UI 2.0 Timer Card
        t_card, tl = _card(body, spacing=6)
        tl.setContentsMargins(12, 8, 12, 8)
        t_top = QHBoxLayout()
        t_top.setSpacing(12)
        hero_col = QVBoxLayout()
        hero_col.setContentsMargins(0, 0, 0, 0)
        hero_col.setSpacing(2)
        t_cap = QLabel("ТАЙМЕР", t_card)
        t_cap.setObjectName("SectionCap")
        self.timer_hero = QLabel("00:00", t_card)
        self.timer_hero.setObjectName("TimerHero")
        self.timer_hero.setTextFormat(Qt.PlainText)
        hero_col.addWidget(t_cap)
        hero_col.addWidget(self.timer_hero)

        self.timer_label = QLabel("Нет активного таймера", t_card)
        self.timer_label.setTextFormat(Qt.PlainText)
        self.timer_label.setWordWrap(True)
        self.btn_cancel_timer = QPushButton("Отменить таймер", t_card)
        self.btn_cancel_timer.clicked.connect(self._cancel_timer_clicked)
        t_top.addLayout(hero_col)
        t_top.addWidget(self.timer_label, 1)
        t_top.addWidget(self.btn_cancel_timer)
        tl.addLayout(t_top)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self.timer_preset_buttons: dict[int, QPushButton] = {}
        for mins in (1, 5, 10, 15, 30):
            btn = QPushButton(f"{mins} мин", t_card)
            btn.setObjectName("QuickChip")
            btn.clicked.connect(lambda _c=False, m=mins: self._start_timer_preset(m))
            self.timer_preset_buttons[mins] = btn
            preset_row.addWidget(btn)
        self.timer_custom_input = QLineEdit(t_card)
        self.timer_custom_input.setPlaceholderText("Напр. 7 мин или 90 сек")
        self.timer_custom_input.setMinimumWidth(140)
        self.timer_custom_input.returnPressed.connect(self.start_custom_timer)
        self.btn_start_timer = QPushButton("Старт", t_card)
        self.btn_start_timer.setObjectName("PrimaryBtn")
        self.btn_start_timer.clicked.connect(self.start_custom_timer)
        preset_row.addWidget(self.timer_custom_input, 1)
        preset_row.addWidget(self.btn_start_timer)
        tl.addLayout(preset_row)

        # Inline Timer Replacement Bar (hidden by default)
        self.timer_replace_bar = QFrame(t_card)
        self.timer_replace_bar.setObjectName("DecisionCard")
        tr_lay = QHBoxLayout(self.timer_replace_bar)
        tr_lay.setContentsMargins(10, 7, 10, 7)
        tr_lay.setSpacing(8)
        self.timer_replace_label = QLabel("Активный таймер уже идёт. Заменить на новый?", self.timer_replace_bar)
        self.timer_replace_label.setTextFormat(Qt.PlainText)
        self.timer_replace_label.setWordWrap(True)
        self.timer_replace_label.setStyleSheet("color:#ffe3a8;font-weight:600;font-size:12px;")
        self.btn_replace_timer_confirm = QPushButton("Заменить активный таймер", self.timer_replace_bar)
        self.btn_replace_timer_confirm.setObjectName("ApproveBtn")
        self.btn_replace_timer_cancel = QPushButton("Отмена", self.timer_replace_bar)
        self.btn_replace_timer_confirm.clicked.connect(self._confirm_replace_timer)
        self.btn_replace_timer_cancel.clicked.connect(self._cancel_replace_timer)
        tr_lay.addWidget(self.timer_replace_label, 1)
        tr_lay.addWidget(self.btn_replace_timer_confirm)
        tr_lay.addWidget(self.btn_replace_timer_cancel)
        self.timer_replace_bar.hide()
        tl.addWidget(self.timer_replace_bar)
        root.addWidget(t_card)

        # Quick Reminder Creation Panel
        c_card, cl = _card(body, spacing=6)
        cl.setContentsMargins(12, 8, 12, 8)
        c_cap = QLabel("БЫСТРОЕ НАПОМИНАНИЕ", c_card)
        c_cap.setObjectName("SectionCap")
        cl.addWidget(c_cap)

        create_row = QHBoxLayout()
        create_row.setSpacing(8)
        self.reminder_text_input = QLineEdit(c_card)
        self.reminder_text_input.setPlaceholderText(
            "О чём напомнить? (или целиком: «завтра в 14:30 позвонить»)"
        )
        self.reminder_text_input.returnPressed.connect(self.create_quick_reminder)
        self.btn_create_reminder = QPushButton("+ Создать напоминание", c_card)
        self.btn_create_reminder.setObjectName("PrimaryBtn")
        self.btn_create_reminder.clicked.connect(self.create_quick_reminder)
        create_row.addWidget(self.reminder_text_input, 1)
        create_row.addWidget(self.btn_create_reminder)
        cl.addLayout(create_row)

        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        self.reminder_chips: dict[str, QPushButton] = {}
        for chip_key, chip_title, _phrase_part in self._QUICK_CHIPS:
            chip = QPushButton(chip_title, c_card)
            chip.setObjectName("QuickChip")
            chip.setCheckable(True)
            chip.setProperty("checked", False)
            chip.clicked.connect(lambda checked, k=chip_key: self._on_chip_toggled(k, checked))
            self.reminder_chips[chip_key] = chip
            chip_row.addWidget(chip)
        chip_row.addStretch(1)
        cl.addLayout(chip_row)
        root.addWidget(c_card)

        # Reminders & notifications card
        r_card, rl = _card(body, spacing=6)
        rl.setContentsMargins(12, 8, 12, 8)
        self.search_input = QLineEdit(r_card)
        self.search_input.setPlaceholderText("Найти напоминание по тексту или дате…")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._apply_filter)
        rl.addWidget(self.search_input)

        self.empty_state_label = QLabel(
            "Нет активных напоминаний — скажите: «Скайнет, напомни…»",
            r_card,
        )
        self.empty_state_label.setObjectName("MutedNote")
        self.empty_state_label.setAlignment(Qt.AlignCenter)
        self.empty_state_label.setWordWrap(True)
        self.empty_state_label.setStyleSheet(
            "color:#86a7a2;font-size:12.5px;padding:14px 10px;background:rgba(8,14,21,150);"
            "border:1px dashed rgba(136,196,188,42);border-radius:8px;"
        )
        rl.addWidget(self.empty_state_label)

        self.list_widget = QListWidget(r_card)
        self.list_widget.setWordWrap(True)
        self.list_widget.setSpacing(4)
        self.list_widget.setMinimumHeight(96)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_widget.currentRowChanged.connect(self._sync_selection)
        self.list_widget.viewport().installEventFilter(self)
        self.list_widget.hide()
        rl.addWidget(self.list_widget, 1)

        # Inline Undo bar for in-place deletion
        self.undo_bar = QFrame(r_card)
        self.undo_bar.setStyleSheet(
            "QFrame {background-color: rgba(38, 184, 160, 24); border: 1px solid rgba(62, 224, 198, 105); border-radius: 8px;}"
        )
        ul = QHBoxLayout(self.undo_bar)
        ul.setContentsMargins(10, 6, 10, 6)
        ul.setSpacing(8)
        self.undo_label = QLabel("Напоминание отменено.", self.undo_bar)
        self.undo_label.setTextFormat(Qt.PlainText)
        self.undo_label.setWordWrap(True)
        self.undo_label.setStyleSheet("color:#c7f7ee;font-size:12px;border:none;background:transparent;")
        self.btn_restore_deleted = QPushButton("Восстановить", self.undo_bar)
        self.btn_restore_deleted.setObjectName("PrimaryBtn")
        self.btn_restore_deleted.setIconSize(QSize(13, 13))
        self.btn_restore_deleted.setIcon(make_icon("undo", 13, "#041614"))
        self.btn_restore_deleted.clicked.connect(self.restore_last_deleted)
        ul.addWidget(self.undo_label, 1)
        ul.addWidget(self.btn_restore_deleted)
        self.undo_bar.hide()
        rl.addWidget(self.undo_bar)

        self.note_label = QLabel("", r_card)
        self.note_label.setTextFormat(Qt.PlainText)
        self.note_label.setWordWrap(True)
        self.note_label.setStyleSheet("color:#8df5e5;font-size:12px;")
        rl.addWidget(self.note_label)

        btn_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_mark_read = QPushButton("Прочитано", r_card)
        self.btn_mark_read.setObjectName("PrimaryBtn")
        self.btn_mark_all = QPushButton("Нет новых", r_card)
        self.btn_remove = QPushButton("Отменить напоминание…", r_card)
        self.btn_remove.setObjectName("DangerBtn")
        self.btn_refresh = QPushButton("Обновить", r_card)
        btn_row.addWidget(self.btn_mark_read)
        btn_row.addWidget(self.btn_mark_all)
        btn_row.addWidget(self.btn_remove)
        btn_row.addWidget(self.btn_refresh)
        rl.addLayout(btn_row)
        root.addWidget(r_card, 1)

        self.btn_mark_read.clicked.connect(self.mark_selected_read)
        self.btn_mark_all.pressed.connect(self._freeze_visible_due)
        self.btn_mark_all.clicked.connect(self.mark_all_visible_read)
        self.btn_remove.clicked.connect(self.request_remove_selected)
        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._refresh_timer_only)

        self._sync_selection()
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not getattr(self.desktop, "smoke", False) and not self.desktop.host.closed:
            if not self._tick_timer.isActive():
                self._tick_timer.start()

    def hideEvent(self, event) -> None:
        self._tick_timer.stop()
        super().hideEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.list_widget.viewport() and event.type() == QEvent.Resize:
            self._relayout_cards()
        return super().eventFilter(watched, event)

    def _on_chip_toggled(self, key: str, checked: bool) -> None:
        for k, btn in self.reminder_chips.items():
            active = (k == key) and bool(checked)
            if btn.isChecked() != active:
                btn.blockSignals(True)
                try:
                    btn.setChecked(active)
                finally:
                    btn.blockSignals(False)
            btn.setProperty("checked", active)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _selected_chip_prefix(self) -> str:
        for chip_key, _title, phrase_part in self._QUICK_CHIPS:
            btn = self.reminder_chips.get(chip_key)
            if btn is not None and btn.isChecked():
                return phrase_part
        return ""

    def _start_timer_preset(self, mins: int) -> None:
        self._last_submitted_source = "timer"
        self.command_requested.emit(f"поставь таймер на {mins} минут")

    def _cancel_timer_clicked(self) -> None:
        self._last_submitted_source = "timer"
        self._hide_replace_bar()
        self.command_requested.emit("отмени таймер")

    def start_custom_timer(self) -> None:
        cmd = _parse_timer_input(self.timer_custom_input.text())
        if not cmd:
            self.note_label.setText("Введите длительность таймера, например: «7 мин» или «90 сек».")
            return
        self._last_submitted_source = "timer"
        self.command_requested.emit(cmd)

    def create_quick_reminder(self) -> None:
        text = self.reminder_text_input.text().strip()
        if not text:
            self.note_label.setText("Введите текст напоминания.")
            return
        chip_prefix = self._selected_chip_prefix()
        if chip_prefix:
            phrase = f"напомни {chip_prefix} {text}"
        else:
            low = text.lower().replace("ё", "е")
            if low.startswith(("напомни ", "создай напоминание ", "поставь напоминание ")):
                phrase = text
            elif low.startswith("напоминание "):
                phrase = "создай " + text
            else:
                phrase = f"напомни {text}"
        self._last_submitted_source = "reminder"
        self.command_requested.emit(phrase)

    def _hide_replace_bar(self) -> None:
        self._replace_nonce = None
        self.timer_replace_bar.hide()

    def _clear_shell_decision_if_matches(self, nonce: str) -> None:
        shell = getattr(self.desktop, "modern_shell", None)
        if shell is not None and getattr(shell.state, "pending_decision", None) is not None:
            if shell.state.pending_decision.nonce == nonce:
                shell.state.pending_decision = None

    def _confirm_replace_timer(self) -> None:
        nonce = self._replace_nonce
        self._hide_replace_bar()
        if not nonce or self.desktop.host.closed:
            return
        try:
            res = self.desktop.client.invoke("approve", nonce)
        except Exception:
            self.note_label.setText("Не удалось заменить таймер.")
            return
        self._clear_shell_decision_if_matches(nonce)
        self.note_label.setText(str(res.get("message") or "Таймер заменён."))
        if res.get("status") == "SUCCEEDED":
            self.timer_custom_input.clear()
        self.refresh(force=True)
        self.state_refreshed.emit()

    def _cancel_replace_timer(self) -> None:
        nonce = self._replace_nonce
        self._hide_replace_bar()
        if not nonce or self.desktop.host.closed:
            return
        try:
            res = self.desktop.client.invoke("reject", nonce)
        except Exception:
            res = {}
        self._clear_shell_decision_if_matches(nonce)
        if res.get("status") == "CANCELLED":
            self.note_label.setText("Замена таймера отменена. Прежний таймер продолжается.")
        else:
            self.note_label.setText(str(res.get("message") or "Замена таймера отменена."))
        self.refresh(force=True)
        self.state_refreshed.emit()

    def on_command_outcome(self, command: str, outcome) -> None:
        """Receive in-place command outcomes routed from ProductionDesktopShell without page switches."""
        if outcome is None:
            return
        kind = str(getattr(outcome, "kind", "") or "")
        msg = str(getattr(outcome, "message", "") or "").strip()
        raw = getattr(outcome, "raw", None) or {}
        dec = getattr(outcome, "decision", None)

        if kind == "decision" and dec is not None and dec.code == "replace":
            self._replace_nonce = dec.nonce
            self.timer_replace_label.setText("Активный таймер уже идёт. Заменить на новый?")
            self.timer_replace_bar.show()
            if msg:
                self.note_label.setText(msg)
            self.refresh(force=True)
            return

        if kind == "completed":
            self._hide_replace_bar()
            if self._last_submitted_source == "reminder" or raw.get("skill") == "CREATE_REMINDER":
                self.reminder_text_input.clear()
            if self._last_submitted_source == "timer" or raw.get("action") == "SET_TIMER":
                self.timer_custom_input.clear()
            deleted = raw.get("deleted_reminder")
            if isinstance(deleted, dict):
                self._last_deleted_reminder = dict(deleted)
                body_txt = str(deleted.get("body") or "").strip()
                self.undo_label.setText(f"Напоминание отменено: {body_txt}" if body_txt else "Напоминание отменено.")
                self.undo_bar.show()
        if msg:
            self.note_label.setText(msg)
        self._last_submitted_source = ""
        self.refresh(force=True)

    def current_row(self):
        item = self.list_widget.currentItem()
        return item.data(Qt.UserRole) if item and not item.isHidden() else None

    def _sync_selection(self) -> None:
        row = self.current_row()
        self.btn_mark_read.setEnabled(bool(row and row.status == "due"))
        self.btn_remove.setEnabled(bool(row and not row.timer))

    def _apply_filter(self) -> None:
        q = self.search_input.text().casefold().strip()
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            haystack = str(item.data(Qt.UserRole + 1) or item.text() or "").casefold()
            item.setHidden(q not in haystack)
        if not self.current_row():
            self.list_widget.setCurrentRow(-1)
        self._sync_selection()

    def _freeze_visible_due(self) -> None:
        rows = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if not item.isHidden():
                r = item.data(Qt.UserRole)
                if r and r.status == "due":
                    rows.append(r)
        self._visible_due_at_press = tuple(rows)

    def _size_row_card(self, item: QListWidgetItem, card: QWidget) -> None:
        vw = self.list_widget.viewport().width()
        target_w = max(260, vw - 22) if vw > 60 else 520
        card.setFixedWidth(target_w)
        card.adjustSize()
        lay = card.layout()
        if lay is not None:
            lay.activate()
            h = lay.heightForWidth(target_w)
            if h <= 0:
                h = card.sizeHint().height()
        else:
            h = card.sizeHint().height()
        item.setSizeHint(QSize(target_w, max(76, h + 16)))

    def _relayout_cards(self) -> None:
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            w = self.list_widget.itemWidget(item)
            if w is not None:
                self._size_row_card(item, w)

    def _build_reminder_card(self, r, when: str) -> tuple[QFrame, str]:
        badge_specs = {
            "due": (
                "Сработало",
                "background-color: rgba(245, 179, 66, 46); border: 1px solid #f5b94c; "
                "border-radius: 6px; padding: 1px 7px; color: #ffe3a8; font-size: 11px; font-weight: 600;",
            ),
            "waiting": (
                "Ожидает",
                "background-color: rgba(38, 184, 160, 38); border: 1px solid #3ae0c5; "
                "border-radius: 6px; padding: 1px 7px; color: #9ef5e6; font-size: 11px; font-weight: 600;",
            ),
            "read": (
                "Прочитано",
                "background-color: rgba(136, 196, 188, 20); border: 1px solid rgba(136, 196, 188, 60); "
                "border-radius: 6px; padding: 1px 7px; color: #96b0ac; font-size: 11px; font-weight: 600;",
            ),
        }
        badge_text, badge_qss = badge_specs.get(r.status, badge_specs["waiting"])

        card = QFrame(self.list_widget)
        card.setStyleSheet(
            "QFrame {background-color: #0e1824; border: 1px solid rgba(136, 196, 188, 42); border-radius: 8px;}"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(6)
        status_pill = QLabel(badge_text, card)
        status_pill.setTextFormat(Qt.PlainText)
        status_pill.setStyleSheet(badge_qss)
        top.addWidget(status_pill)

        if r.timer:
            timer_pill = QLabel("Таймер", card)
            timer_pill.setTextFormat(Qt.PlainText)
            timer_pill.setStyleSheet(
                "background-color: rgba(74, 212, 224, 34); border: 1px solid rgba(74, 212, 224, 130); "
                "border-radius: 6px; padding: 1px 7px; color: #b6f2fa; font-size: 11px; font-weight: 600;"
            )
            top.addWidget(timer_pill)

        when_lbl = QLabel(when, card)
        when_lbl.setTextFormat(Qt.PlainText)
        when_lbl.setStyleSheet("color:#96b0ac;font-size:11.5px;border:none;background:transparent;")
        top.addWidget(when_lbl)
        top.addStretch(1)

        if r.status == "due":
            btn_read = QPushButton("Прочитано", card)
            btn_read.setObjectName("PrimaryBtn")
            btn_read.setCursor(Qt.PointingHandCursor)
            btn_read.setIconSize(QSize(12, 12))
            btn_read.setIcon(make_icon("check", 12, "#041614"))
            btn_read.setStyleSheet("padding: 3px 9px; font-size: 11.5px;")
            btn_read.setMinimumHeight(24)
            btn_read.setFocusPolicy(Qt.NoFocus)
            btn_read.clicked.connect(lambda _c=False, row_obj=r: self._mark_rows((row_obj,)))
            top.addWidget(btn_read)
        if not r.timer:
            btn_del = QPushButton("Удалить", card)
            btn_del.setObjectName("DangerBtn")
            btn_del.setCursor(Qt.PointingHandCursor)
            btn_del.setIconSize(QSize(12, 12))
            btn_del.setIcon(make_icon("trash", 12, "#ffc5cc"))
            btn_del.setStyleSheet("padding: 3px 9px; font-size: 11.5px;")
            btn_del.setMinimumHeight(24)
            btn_del.setFocusPolicy(Qt.NoFocus)
            btn_del.clicked.connect(lambda _c=False, row_obj=r: self._remove_row(row_obj))
            top.addWidget(btn_del)

        lay.addLayout(top)

        body_lbl = QLabel(str(r.body), card)
        body_lbl.setTextFormat(Qt.PlainText)
        body_lbl.setWordWrap(True)
        body_lbl.setStyleSheet("color:#eaf4f2;font-size:13px;border:none;background:transparent;")
        lay.addWidget(body_lbl)

        search_text = f"{badge_text} {'Таймер ' if r.timer else ''}{when} {r.body}"
        return card, search_text

    def _refresh_timer_only(self) -> None:
        host = self.desktop.host
        if host.closed:
            self._tick_timer.stop()
            self.timer_hero.setText("--:--")
            self.timer_label.setText("Сеанс закрыт — требуется перезапуск.")
            self.btn_cancel_timer.setEnabled(False)
            return
        try:
            now = host.ready()
            snap = TimerReader(host.profile).read()
            if snap.active(now):
                rem = max(0, snap.deadline - now)
                mm, ss = divmod(rem, 60)
                hh, mm = divmod(mm, 60)
                span = f"{hh:02d}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}"
                self.timer_hero.setText(span)
                self.timer_label.setText(f"Активен · осталось {span}")
                self.btn_cancel_timer.setEnabled(True)
            elif snap.state == "active" and snap.operation in dict(host.world.alerts()):
                self.timer_hero.setText("00:00")
                self.timer_label.setText("Таймер завершился — отметьте уведомление прочитанным.")
                self.btn_cancel_timer.setEnabled(False)
            else:
                self.timer_hero.setText("00:00")
                self.timer_label.setText("Нет активного таймера.")
                self.btn_cancel_timer.setEnabled(False)
            if self._replace_nonce is not None:
                if not host.pending or host.pending[0] != self._replace_nonce:
                    self._hide_replace_bar()
        except Exception:
            pass

    def refresh(self, *, force: bool = False) -> int:
        host = self.desktop.host
        if host.closed:
            self.timer_hero.setText("--:--")
            self.timer_label.setText("Сеанс закрыт — требуется перезапуск.")
            self.btn_cancel_timer.setEnabled(False)
            self.btn_mark_read.setEnabled(False)
            self.btn_mark_all.setEnabled(False)
            self.btn_remove.setEnabled(False)
            self._hide_replace_bar()
            return 0
        try:
            now = host.ready()
            snap = TimerReader(host.profile).read()
            if snap.active(now):
                rem = max(0, snap.deadline - now)
                mm, ss = divmod(rem, 60)
                hh, mm = divmod(mm, 60)
                span = f"{hh:02d}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}"
                self.timer_hero.setText(span)
                self.timer_label.setText(f"Активен · осталось {span}")
                self.btn_cancel_timer.setEnabled(True)
            elif snap.state == "active" and snap.operation in dict(host.world.alerts()):
                self.timer_hero.setText("00:00")
                self.timer_label.setText("Таймер завершился — отметьте уведомление прочитанным.")
                self.btn_cancel_timer.setEnabled(False)
            else:
                self.timer_hero.setText("00:00")
                self.timer_label.setText("Нет активного таймера.")
                self.btn_cancel_timer.setEnabled(False)

            if self._replace_nonce is not None:
                if not host.pending or host.pending[0] != self._replace_nonce:
                    self._hide_replace_bar()

            rows = host.world.notices()
        except Exception:
            self.note_label.setText("Не удалось прочитать список уведомлений.")
            return 0

        due_count = sum(1 for r in rows if r.status == "due")
        if not force and rows == self._rows:
            return due_count
        selected = self.current_row()
        self._rows = rows
        self.list_widget.clear()
        labels = ("due", "waiting", "read")
        counts = dict.fromkeys(labels, 0)
        for group in labels:
            for r in rows:
                if r.status != group:
                    continue
                counts[group] += 1
                when = time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(r.deadline))
                card, search_text = self._build_reminder_card(r, when)
                item = QListWidgetItem("")
                item.setData(Qt.UserRole, r)
                item.setData(Qt.UserRole + 1, search_text)
                self.list_widget.addItem(item)
                self.list_widget.setItemWidget(item, card)
                self._size_row_card(item, card)
                if selected == r:
                    self.list_widget.setCurrentItem(item)
        self._apply_filter()
        has_items = self.list_widget.count() > 0
        self.list_widget.setVisible(has_items)
        self.empty_state_label.setVisible(not has_items)
        self.summary_label.setText(
            f"Новых {counts['due']}  ·  Запланировано {counts['waiting']}  ·  Прочитано {counts['read']}"
        )
        self.btn_mark_all.setEnabled(counts["due"] > 0)
        self.btn_mark_all.setText(f"Все прочитаны ({counts['due']})" if counts["due"] else "Нет новых")
        return counts["due"]

    def mark_selected_read(self) -> None:
        row = self.current_row()
        if row and row.status == "due":
            self._mark_rows((row,))

    def mark_all_visible_read(self) -> None:
        frozen, self._visible_due_at_press = self._visible_due_at_press, None
        if frozen is None:
            self._freeze_visible_due()
            frozen, self._visible_due_at_press = self._visible_due_at_press, None
        if frozen:
            self._mark_rows(frozen)

    def _mark_rows(self, rows: tuple) -> None:
        host = self.desktop.host
        try:
            host.mark_read(rows)
            self.refresh(force=True)
            msg = f"Отмечено прочитанными: {len(rows)}."
            if host.pending and any(r.timer for r in rows):
                msg += " Сбросьте прежний вопрос и повторите команду целиком."
            elif any(r.timer for r in rows):
                msg += " Теперь можно поставить новый таймер."
        except ValueError:
            msg = "Список изменился. Проверьте уведомления заново."
        except Exception:
            msg = "Прочтение не подтверждено. Проверьте список после перезапуска."
        self.note_label.setText(msg)
        self.state_refreshed.emit()

    def _remove_row(self, row) -> None:
        if not row or row.timer:
            return
        d = self.desktop
        h = d.host
        if d.worker or d.standby or h.pending or h.dictating():
            self.note_label.setText("Сначала завершите голосовой ввод, диктовку или текущее решение.")
            return
        try:
            draft = h.draft_removal(row)
            status = draft.get("status")
            if status == "SUCCEEDED":
                deleted = draft.get("deleted_reminder")
                if not isinstance(deleted, dict):
                    deleted = {"deadline": row.deadline, "body": row.body}
                self._last_deleted_reminder = dict(deleted)
                body_txt = str(deleted.get("body") or row.body)
                self.undo_label.setText(f"Напоминание отменено: {body_txt}")
                self.undo_bar.show()
                self.note_label.setText("Напоминание отменено.")
                self.refresh(force=True)
                self.state_refreshed.emit()
                return
            if status == "ASK" and draft.get("code") == "action":
                self.note_label.setText("Подтвердите или отмените удаление на карточке решения.")
                self.decision_proposed.emit(f"Отменить напоминание: {row.body}", draft)
                return
            self.note_label.setText("Не удалось подготовить отмену. Проверьте список и диагностику.")
        except Exception:
            self.note_label.setText("Не удалось подготовить отмену. Проверьте профиль.")

    def request_remove_selected(self) -> None:
        self._remove_row(self.current_row())

    def restore_last_deleted(self) -> None:
        info = self._last_deleted_reminder
        if not info or self.desktop.host.closed:
            self.undo_bar.hide()
            return
        try:
            res = self.desktop.client.invoke("restore_reminder", int(info["deadline"]), str(info["body"]))
        except Exception:
            self.note_label.setText("Не удалось восстановить напоминание.")
            return
        if res.get("status") == "SUCCEEDED":
            self._last_deleted_reminder = None
            self.undo_bar.hide()
            self.refresh(force=True)
            self.note_label.setText("Напоминание восстановлено.")
            self.state_refreshed.emit()
        else:
            self.note_label.setText(str(res.get("message") or "Не удалось восстановить напоминание."))


class _ChatCognitiveBridge(QObject):
    delta = Signal(int, str)
    think_delta = Signal(int, str)
    finished = Signal(int, object)


class _SeedTrainerBridge(QObject):
    progress = Signal(dict)
    exam_progress = Signal(int, int, object)
    finished = Signal(str, object)


class _ChatSidebarItemDelegate(QStyledItemDelegate):
    """QPainter-rendered 2-line glass card delegate with guaranteed mouse-hover highlighting."""

    CARD_HEIGHT = 54
    CORNER_RADIUS = 10.0

    def __init__(self, list_widget: QListWidget, parent=None):
        super().__init__(parent or list_widget)
        self._list = list_widget
        self._hovered_row: int = -1
        list_widget.setMouseTracking(True)
        list_widget.setAttribute(Qt.WA_Hover, True)
        vp = list_widget.viewport()
        if vp is not None:
            vp.setMouseTracking(True)
            vp.setAttribute(Qt.WA_Hover, True)
            vp.installEventFilter(self)

    @property
    def hovered_row(self) -> int:
        return self._hovered_row

    def set_hovered_row(self, row: int) -> None:
        new_row = int(row)
        if new_row != self._hovered_row:
            self._hovered_row = new_row
            try:
                vp = self._list.viewport()
                if vp is not None:
                    vp.update()
            except RuntimeError:
                pass

    def eventFilter(self, watched, event) -> bool:
        try:
            vp = self._list.viewport()
        except RuntimeError:
            return False
        if watched is vp:
            et = event.type()
            if et in (QEvent.MouseMove, QEvent.HoverMove, QEvent.HoverEnter):
                pos_fn = getattr(event, "position", None)
                pt = pos_fn().toPoint() if callable(pos_fn) else event.pos()
                try:
                    idx = self._list.indexAt(pt)
                except RuntimeError:
                    return False
                self.set_hovered_row(idx.row() if idx.isValid() else -1)
            elif et in (QEvent.Leave, QEvent.HoverLeave):
                self.set_hovered_row(-1)
        return super().eventFilter(watched, event)

    def sizeHint(self, option, index) -> QSize:
        w = max(120, option.rect.width()) if option.rect.width() > 0 else 184
        return QSize(w, self.CARD_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        rect = QRectF(option.rect.adjusted(4, 2, -4, -2))
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hovered = (not is_selected) and (
            index.row() == self._hovered_row or bool(option.state & QStyle.State_MouseOver)
        )

        if is_selected:
            painter.setBrush(QColor(42, 188, 168, 56))
            painter.setPen(QPen(QColor(104, 246, 224, 155), 1.0))
            painter.drawRoundedRect(rect, self.CORNER_RADIUS, self.CORNER_RADIUS)
            accent = QRectF(rect.left() + 2.5, rect.top() + 8.0, 3.0, max(10.0, rect.height() - 16.0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#4ae0ca"))
            painter.drawRoundedRect(accent, 1.5, 1.5)
        elif is_hovered:
            painter.setBrush(QColor(74, 224, 202, 46))
            painter.setPen(QPen(QColor(106, 242, 220, 118), 1.0))
            painter.drawRoundedRect(rect, self.CORNER_RADIUS, self.CORNER_RADIUS)

        title = str(index.data(Qt.DisplayRole) or "")
        subtitle = str(index.data(_SIDEBAR_SUBTITLE_ROLE) or "")
        is_arch = bool(index.data(_SIDEBAR_ARCHIVE_ROLE))

        title_font = option.font
        title_font.setPointSizeF(9.5)
        title_font.setBold(is_selected)
        painter.setFont(title_font)
        painter.setPen(QColor("#f2fbf9") if is_selected else QColor("#e8f6f3"))
        title_rect = rect.adjusted(12.0, 6.0, -10.0, -24.0)
        fm_t = QFontMetrics(title_font)
        elided_title = fm_t.elidedText(title, Qt.ElideRight, max(20, int(title_rect.width())))
        painter.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter, elided_title)

        sub_font = option.font
        sub_font.setPointSizeF(8.2)
        sub_font.setBold(False)
        painter.setFont(sub_font)
        painter.setPen(QColor("#92c9be") if is_arch else QColor("#7fa39d"))
        sub_rect = rect.adjusted(12.0, 27.0, -10.0, -5.0)
        fm_s = QFontMetrics(sub_font)
        elided_sub = fm_s.elidedText(subtitle, Qt.ElideRight, max(20, int(sub_rect.width())))
        painter.drawText(sub_rect, Qt.AlignLeft | Qt.AlignVCenter, elided_sub)

        painter.restore()


class _ChatStackWidget(QStackedWidget):
    """QStackedWidget whose size hints track ONLY the active page so hidden Memory view adds 0 px height."""

    def sizeHint(self) -> QSize:
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        cur = self.currentWidget()
        return cur.minimumSizeHint() if cur is not None else super().minimumSizeHint()


class _SmoothPixelChatListWidget(QListWidget):
    """QListWidget tuned for smooth ScrollPerPixel wheel scrolling across long multi-paragraph bubbles."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(28)

    def scroll_wheel_pixels(self, event) -> bool:
        sb = self.verticalScrollBar()
        if sb is None or sb.maximum() <= sb.minimum():
            return False
        px_delta = event.pixelDelta()
        ang_delta = event.angleDelta()
        dy_px = 0
        if not px_delta.isNull() and px_delta.y() != 0:
            dy_px = -int(px_delta.y())
        elif not ang_delta.isNull() and ang_delta.y() != 0:
            step = max(20, int(sb.singleStep()))
            dy_px = -int(round(float(ang_delta.y()) * float(step * 3) / 120.0))
            if dy_px == 0:
                dy_px = -1 if ang_delta.y() > 0 else 1
        if dy_px == 0:
            return False
        new_val = max(sb.minimum(), min(sb.maximum(), sb.value() + dy_px))
        sb.setValue(new_val)
        event.accept()
        return True

    def wheelEvent(self, event) -> None:
        if self.scroll_wheel_pixels(event):
            return
        super().wheelEvent(event)


class CoreChatPage(QWidget):
    """Dialogue with the Core 2.0: two-column Antigravity-inspired chat over Cognitive Core v2 + Proof Core.

    Shares the single profile `chat.sqlite3` and 0.8.9 archive (`0` byte mutation of `chat-089.json`).
    Answers are strictly informational and NEVER dispatched to Host (ActionAuthority A2).
    """

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self.profile_path = Path(desktop.host.profile.path).resolve()
        self._session = ChatSessionState.for_desktop(desktop, self.profile_path)
        self.db: sqlite3.Connection | None = None
        self.runtime = None
        self.runtime_error = ""
        self.pending = None
        self.active = None
        self._req_seq = 0
        self._reloading_dialogs = False
        self._syncing_sidebar = False
        self.unsent_texts: tuple[str, ...] = ()
        self.dialog = QPersistentModelIndex()
        self.archive: dict = {}
        self._all_archive: dict = {}
        self._hidden_archive_ids: set[int] = set()
        self._initialized = False
        self._last_deleted_dialog: dict | None = None
        self._sidebar_user_override: bool | None = None
        self._last_width_wide: bool | None = None
        self._chat_brain_mode: str = "auto_8b"
        self._chat_own_seed_id: str = ""
        self._web_fetcher_fn: Callable[[str], str] | None = None
        self._active_cognitive: dict | None = None
        self._cog_run_seq: int = 0
        self._cog_bridge = _ChatCognitiveBridge(self)
        self._cog_bridge.delta.connect(self._on_cognitive_delta)
        self._cog_bridge.think_delta.connect(self._on_cognitive_think_delta)
        self._cog_bridge.finished.connect(self._on_cognitive_finished)
        self._stream_flush_timer = QTimer(self)
        self._stream_flush_timer.setInterval(33)
        self._stream_flush_timer.timeout.connect(self._flush_streaming_bubble)
        self._stream_dirty: bool = False
        self._model_menu: QMenu | None = None
        self._in_relayout_bubbles: bool = False
        self._copy_dialog_feedback_active: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 8, 16, 8)
        root.setSpacing(6)

        # Top header bar
        top = QHBoxLayout()
        top.setSpacing(8)
        self.btn_toggle_sidebar = QPushButton("", self)
        self.btn_toggle_sidebar.setObjectName("HeaderIconBtn")
        self.btn_toggle_sidebar.setIconSize(QSize(15, 15))
        self.btn_toggle_sidebar.setIcon(make_icon("sidebar", 15, "#c9e7e2"))
        self.btn_toggle_sidebar.setFixedSize(34, 32)
        self.btn_toggle_sidebar.setToolTip("Свернуть или раскрыть список диалогов")
        self.btn_toggle_sidebar.setAccessibleName("Список диалогов")
        self.btn_toggle_sidebar.setCursor(Qt.PointingHandCursor)

        title = QLabel("Диалог с Ядром", self)
        title.setObjectName("PageTitle")
        self.contour_badge = QLabel("Доказательный контур", self)
        self.contour_badge.setObjectName("ChatContourBadge")

        # Hidden 1:1 F05 model combo (synchronized bidirectionally with sidebar_list)
        self.dialogs = _WheelSafeComboBox(self)
        self.dialogs.setMinimumWidth(156)
        self.dialogs.setMaximumWidth(340)
        self.dialogs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.dialogs.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.dialogs.setMinimumContentsLength(12)
        self.dialogs.view().setMinimumWidth(340)
        self.dialogs.hide()

        self.btn_copy_dialog = QPushButton("Копировать диалог", self)
        self.btn_copy_dialog.setIconSize(QSize(13, 13))
        self.btn_copy_dialog.setIcon(make_icon("copy", 13, "#d6ebe7"))
        self.btn_copy_dialog.setToolTip("Скопировать весь текущий диалог в буфер обмена")
        self.btn_copy_dialog.setAccessibleName("Копировать диалог")
        self.btn_copy_dialog.setCursor(Qt.PointingHandCursor)
        self.btn_copy_dialog.setEnabled(False)

        self.btn_new = QPushButton("Новый диалог", self)
        self.btn_delete_dialog = QPushButton("", self)
        self.btn_delete_dialog.setObjectName("DangerBtn")
        self.btn_delete_dialog.setProperty("iconOnly", True)
        self.btn_delete_dialog.setIconSize(QSize(15, 15))
        self.btn_delete_dialog.setIcon(make_icon("trash", 15, "#ffc5cc"))
        self.btn_delete_dialog.setFixedSize(36, 34)
        self.btn_delete_dialog.setToolTip("Удалить выбранный диалог")
        self.btn_delete_dialog.setAccessibleName("Удалить диалог")
        self.btn_delete_dialog.setCursor(Qt.PointingHandCursor)
        self.btn_delete_dialog.setEnabled(False)

        top.addWidget(self.btn_toggle_sidebar)
        top.addWidget(title)
        top.addWidget(self.contour_badge)
        top.addStretch(1)
        top.addWidget(self.btn_copy_dialog)
        top.addWidget(self.btn_new)
        top.addWidget(self.btn_delete_dialog)
        root.addLayout(top)

        self.dialog_workspace = QWidget(self)

        # Two-column workspace: collapsible left chat sidebar + right message workspace
        body = QHBoxLayout(self.dialog_workspace)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)

        self.sidebar_panel = QFrame(self)
        self.sidebar_panel.setObjectName("ChatSidebarPanel")
        self.sidebar_panel.setFixedWidth(228)
        self.sidebar_panel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        sb_lay = QVBoxLayout(self.sidebar_panel)
        sb_lay.setContentsMargins(8, 8, 8, 8)
        sb_lay.setSpacing(6)

        self.sidebar_search = QLineEdit(self.sidebar_panel)
        self.sidebar_search.setObjectName("ChatSidebarSearch")
        self.sidebar_search.setPlaceholderText("Поиск по диалогам…")
        self.sidebar_search.setClearButtonEnabled(True)
        self.sidebar_search.textChanged.connect(self._on_sidebar_search_changed)
        sb_lay.addWidget(self.sidebar_search)

        self.sidebar_list = QListWidget(self.sidebar_panel)
        self.sidebar_list.setObjectName("ChatSidebarList")
        self.sidebar_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sidebar_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.sidebar_list.setFocusPolicy(Qt.NoFocus)
        self.sidebar_list.setSpacing(1)
        self.sidebar_delegate = _ChatSidebarItemDelegate(self.sidebar_list, self.sidebar_list)
        self.sidebar_list.setItemDelegate(self.sidebar_delegate)
        self.sidebar_list.currentRowChanged.connect(self._on_sidebar_row_changed)
        self.sidebar_list.itemClicked.connect(self._on_sidebar_item_clicked)
        sb_lay.addWidget(self.sidebar_list, 1)
        body.addWidget(self.sidebar_panel, 0)

        # Right main workspace
        main_col = QVBoxLayout()
        main_col.setContentsMargins(0, 0, 0, 0)
        main_col.setSpacing(6)

        self.archive_warn = QLabel("", self)
        self.archive_warn.setStyleSheet("color:#ffd27a;font-size:11.5px;")
        self.archive_warn.setWordWrap(True)
        self.archive_warn.hide()
        main_col.addWidget(self.archive_warn)

        # Non-blocking inline Undo bar for deleted live & archive dialogs (hidden by default -> 0 px impact)
        self.dialog_undo_bar = QFrame(self)
        self.dialog_undo_bar.setObjectName("ChatUndoBar")
        du_lay = QHBoxLayout(self.dialog_undo_bar)
        du_lay.setContentsMargins(10, 6, 10, 6)
        du_lay.setSpacing(8)
        self.dialog_undo_label = QLabel("Диалог удалён.", self.dialog_undo_bar)
        self.dialog_undo_label.setTextFormat(Qt.PlainText)
        self.dialog_undo_label.setWordWrap(True)
        self.dialog_undo_label.setStyleSheet("color:#c7f7ee;font-size:12px;border:none;background:transparent;")
        self.btn_restore_dialog = QPushButton("Восстановить", self.dialog_undo_bar)
        self.btn_restore_dialog.setObjectName("PrimaryBtn")
        self.btn_restore_dialog.setIconSize(QSize(13, 13))
        self.btn_restore_dialog.setIcon(make_icon("undo", 13, "#041614"))
        self.btn_dismiss_dialog_undo = QPushButton("", self.dialog_undo_bar)
        self.btn_dismiss_dialog_undo.setObjectName("ChatUndoCloseBtn")
        self.btn_dismiss_dialog_undo.setIconSize(QSize(12, 12))
        self.btn_dismiss_dialog_undo.setIcon(make_icon("close", 12, "#9debe0"))
        self.btn_dismiss_dialog_undo.setFixedSize(26, 26)
        self.btn_dismiss_dialog_undo.setToolTip("Скрыть уведомление")
        self.btn_dismiss_dialog_undo.setAccessibleName("Скрыть уведомление")
        du_lay.addWidget(self.dialog_undo_label, 1)
        du_lay.addWidget(self.btn_restore_dialog)
        du_lay.addWidget(self.btn_dismiss_dialog_undo)
        self.dialog_undo_bar.hide()
        main_col.addWidget(self.dialog_undo_bar)

        self._dialog_undo_timer = QTimer(self)
        self._dialog_undo_timer.setSingleShot(True)
        self._dialog_undo_timer.setInterval(10_000)
        self._dialog_undo_timer.timeout.connect(self._dismiss_dialog_undo_bar)

        self.messages = _SmoothPixelChatListWidget(self)
        self.messages.setObjectName("ChatMessagesList")
        self.messages.setWordWrap(True)
        self.messages.setSpacing(6)
        self.messages.setMinimumHeight(56)
        self.messages.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.messages.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.messages.verticalScrollBar().setSingleStep(28)
        self.messages.setStyleSheet(
            "QListWidget#ChatMessagesList { background-color: #080e15; border: 1px solid rgba(136, 196, 188, 36); "
            "border-radius: 10px; padding: 6px; outline: 0px; }"
            "QListWidget#ChatMessagesList::item { padding: 2px 2px; background: transparent; border: none; border-radius: 10px; }"
            "QListWidget#ChatMessagesList::item:selected { background-color: rgba(74, 224, 202, 10); border: none; }"
            "QListWidget#ChatMessagesList QScrollBar:vertical { background: rgba(10, 18, 28, 165); width: 8px; "
            "margin: 4px 2px 4px 0px; border-radius: 4px; }"
            "QListWidget#ChatMessagesList QScrollBar::handle:vertical { background-color: rgba(94, 232, 208, 96); "
            "min-height: 30px; border-radius: 4px; }"
            "QListWidget#ChatMessagesList QScrollBar::handle:vertical:hover { background-color: rgba(114, 246, 224, 162); }"
            "QListWidget#ChatMessagesList QScrollBar::add-line:vertical, "
            "QListWidget#ChatMessagesList QScrollBar::sub-line:vertical { background: none; border: none; height: 0px; width: 0px; }"
            "QListWidget#ChatMessagesList QScrollBar::add-page:vertical, "
            "QListWidget#ChatMessagesList QScrollBar::sub-page:vertical { background: transparent; }"
        )
        self.messages.currentItemChanged.connect(self._show_details)
        self.messages.viewport().installEventFilter(self)

        # Welcome clickable example chips when current dialog is empty
        self.empty_welcome_card = QFrame(self)
        self.empty_welcome_card.setObjectName("PanelCard")
        ewl = QVBoxLayout(self.empty_welcome_card)
        ewl.setContentsMargins(10, 7, 10, 7)
        ewl.setSpacing(5)
        ew_lbl = QLabel("Начните диалог с Ядром Скайнет или выберите пример вопроса:", self.empty_welcome_card)
        ew_lbl.setObjectName("MutedNote")
        ew_lbl.setWordWrap(True)
        ew_lbl.setMinimumWidth(0)
        ew_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        ewl.addWidget(ew_lbl)
        ew_chips = _CompactFlowLayout(h_spacing=6, v_spacing=6)
        self.chat_example_buttons: list[QPushButton] = []
        for sample_q in (
            "Объясни, как устроен SkynetVS",
            "Проверь логи и проведи самодиагностику",
            "Как работают подтверждения действий?",
        ):
            chip = QPushButton(sample_q, self.empty_welcome_card)
            chip.setObjectName("ExampleChip")
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _c=False, q=sample_q: self._fill_example_question(q))
            ew_chips.addWidget(chip)
            self.chat_example_buttons.append(chip)
        ewl.addLayout(ew_chips)
        main_col.addWidget(self.empty_welcome_card)
        main_col.addWidget(self.messages, 4)

        self.toggle_details = QPushButton("Доказательство и сертификат", self)
        self.toggle_details.setIconSize(QSize(13, 13))
        self.toggle_details.setIcon(make_icon("chevron_right", 13, "#d6ebe7"))
        self.toggle_details.setCheckable(True)
        main_col.addWidget(self.toggle_details, 0, Qt.AlignLeft)

        self.tabs = QTabWidget(self)
        self.tabs.setMinimumHeight(80)
        self.tabs.setMaximumHeight(152)
        self.pages: list[QPlainTextEdit] = []
        for tab_title in ("Интерпретация", "Канонический вопрос", "Предпосылки", "Доказательство"):
            view = QPlainTextEdit(self.tabs)
            view.setReadOnly(True)
            self.tabs.addTab(view, tab_title)
            self.pages.append(view)
        self.tabs.hide()
        self.toggle_details.toggled.connect(self._on_details_toggled)
        main_col.addWidget(self.tabs, 1)

        self.unsent_bar = QFrame(self)
        self.unsent_bar.setStyleSheet(
            "QFrame {background:#2b2314;border:1px solid #8a6420;border-radius:6px;padding:4px}"
        )
        unsent_lay = QHBoxLayout(self.unsent_bar)
        unsent_lay.setContentsMargins(8, 4, 8, 4)
        self.unsent_label = QLabel("", self.unsent_bar)
        self.unsent_label.setTextFormat(Qt.PlainText)
        self.unsent_label.setWordWrap(True)
        self.unsent_label.setStyleSheet("color:#ffd88c;font-size:11.5px;border:none;background:transparent;")
        self.btn_swap_unsent = QPushButton("Поменять с полем ввода", self.unsent_bar)
        self.btn_swap_unsent.clicked.connect(self.swap_unsent_draft)
        self.btn_discard_unsent = QPushButton("Убрать", self.unsent_bar)
        self.btn_discard_unsent.clicked.connect(self.discard_unsent_draft)
        unsent_lay.addWidget(self.unsent_label, 1)
        unsent_lay.addWidget(self.btn_swap_unsent)
        unsent_lay.addWidget(self.btn_discard_unsent)
        self.unsent_bar.hide()
        main_col.addWidget(self.unsent_bar)

        self.input = QPlainTextEdit(self)
        self.input.setObjectName("ChatInputEdit")
        self.input.setPlaceholderText("Задайте вопрос Ядру (Ctrl+Enter — отправить)…")
        self.input.setMinimumHeight(42)
        self.input.setMaximumHeight(74)
        main_col.addWidget(self.input)

        # Single compact bottom bar (brain capsule + deep think + web search + self-diag + status + cancel + send)
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.btn_model_picker = QPushButton("Авто · Qwen3-8B", self)
        self.btn_model_picker.setObjectName("ChatModelCapsule")
        self.btn_model_picker.setIconSize(QSize(13, 13))
        self.btn_model_picker.setIcon(make_icon("brain", 13, "#7ff5e3"))
        self.btn_model_picker.setToolTip("Выбор локальной модели для «Диалога с Ядром 2.0»")
        self.btn_model_picker.setCursor(Qt.PointingHandCursor)

        self.btn_deep_think = QPushButton("Глубокий разбор", self)
        self.btn_deep_think.setObjectName("ChatPillToggle")
        self.btn_deep_think.setCheckable(True)
        self.btn_deep_think.setToolTip("Включить пошаговое рассуждение (<think>) во вкладке «Доказательство»")
        self.btn_deep_think.setCursor(Qt.PointingHandCursor)

        self.chk_web_search = QPushButton("Свежий поиск", self)
        self.chk_web_search.setObjectName("ChatPillToggle")
        self.chk_web_search.setCheckable(True)
        self.chk_web_search.setChecked(True)
        self.chk_web_search.setIconSize(QSize(13, 13))
        self.chk_web_search.setIcon(make_icon("globe", 13, "#7ff5e3"))
        self.chk_web_search.setToolTip(
            "Умный Свежий поиск (вкл. по умолчанию): автоматически проверяет в сети только свежие события/релизы/курсы (HTTPS + Taint-Shield). Выключите для 100% офлайн-режима."
        )
        self.chk_web_search.setAccessibleName("Свежий поиск")
        self.chk_web_search.setCursor(Qt.PointingHandCursor)

        self.btn_self_diag = QPushButton("Самодиагностика", self)
        self.btn_self_diag.setObjectName("ChatPillBtn")
        self.btn_self_diag.setToolTip("Проверить 4 журнала Flight Recorder и статус систем")
        self.btn_self_diag.setCursor(Qt.PointingHandCursor)

        self.status_label = QLabel("Готов к вопросу", self)
        self.status_label.setObjectName("MutedNote")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(0)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        self.btn_cancel = QPushButton("Отменить", self)
        self.btn_cancel.setEnabled(False)
        self.btn_send = QPushButton("Отправить", self)
        self.btn_send.setObjectName("PrimaryBtn")

        bottom.addWidget(self.btn_model_picker, 0)
        bottom.addWidget(self.btn_deep_think, 0)
        bottom.addWidget(self.chk_web_search, 0)
        bottom.addWidget(self.btn_self_diag, 0)
        bottom.addWidget(self.status_label, 1)
        bottom.addWidget(self.btn_cancel, 0)
        bottom.addWidget(self.btn_send, 0)
        main_col.addLayout(bottom)

        body.addLayout(main_col, 1)
        root.addWidget(self.dialog_workspace, 1)

        self.btn_toggle_sidebar.clicked.connect(self.toggle_sidebar)
        self.btn_copy_dialog.clicked.connect(self.copy_current_dialog)
        self.btn_new.clicked.connect(self.new_dialog)
        self.btn_delete_dialog.clicked.connect(self.delete_current_dialog)
        self.btn_restore_dialog.clicked.connect(self.restore_deleted_dialog)
        self.btn_dismiss_dialog_undo.clicked.connect(self._dismiss_dialog_undo_bar)
        self.btn_model_picker.clicked.connect(self.open_model_picker_menu)
        self.btn_deep_think.toggled.connect(self._on_deep_think_toggled)
        self.chk_web_search.toggled.connect(self._on_web_search_toggled)
        self.btn_self_diag.clicked.connect(self.run_self_diagnosis)
        self.btn_send.clicked.connect(self.submit)
        self.btn_cancel.clicked.connect(self.cancel_request)
        self.dialogs.model().rowsAboutToBeRemoved.connect(self._on_rows_removed)
        self.dialogs.currentIndexChanged.connect(self._select_dialog)
        self._shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.input)
        self._shortcut.activated.connect(self.submit)
        self._load_chat_prefs()
        self.refresh_memory_badge()
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def _memory_store(self):
        from skynet.nlu.cognitive_memory_v2 import CognitiveMemoryStoreV2

        return CognitiveMemoryStoreV2(self.profile_path)

    def refresh_memory_badge(self) -> int:
        try:
            cnt = self._memory_store().count_facts()
        except Exception:
            cnt = 0
        shell = getattr(self.desktop, "modern_shell", None)
        if shell is not None:
            lp = getattr(shell, "learning_page", None)
            if lp is not None and hasattr(lp, "refresh_memory_view"):
                try:
                    lp.refresh_memory_view()
                except Exception:
                    pass
        return cnt

    def _cognitive_client(self):
        cog = getattr(self.desktop, "cognitive_core", None)
        if cog is not None:
            return cog
        shell = getattr(self.desktop, "modern_shell", None)
        return getattr(shell, "cognitive_core", None)

    def _sync_contour_badge(self) -> None:
        llm_mode = str(self.desktop.options.get("llm_mode") or "auto_hybrid").strip().lower()
        policy = getattr(self.desktop.host, "policy", "strict_lab")
        m = self._chat_brain_mode
        if m == "proof_core" or policy == "strict_lab" or llm_mode == "off":
            txt = "Доказательный контур"
        elif m == "cpu_1_7b" or llm_mode == "cpu_eco":
            txt = "Эко-контур · Qwen3-1.7B"
        elif m == "moe_35b":
            txt = "Экспертный контур · Qwen3.6-35B MoE"
        elif m == "own_seed":
            sp = self._resolve_active_own_seed_spec()
            disp = sp.display_name if sp is not None else "Skynet-Seed v0.3"
            txt = f"Своя сеть · {disp}"
        else:
            txt = "Нейро-контур · Qwen3-8B"
        self.contour_badge.setText(txt)

    def _load_chat_prefs(self) -> None:
        from skynet import profile as skynet_profile
        from skynet.nlu.cognitive_core_v2 import CHAT_UI_PREFS_FILENAME, load_chat_ui_prefs

        prefs_exists = False
        try:
            if self.profile_path is not None:
                prefs_exists = (skynet_profile.runtime_dir(Path(self.profile_path)) / CHAT_UI_PREFS_FILENAME).is_file()
        except Exception:
            prefs_exists = False
        prefs = load_chat_ui_prefs(self.profile_path)
        self._chat_brain_mode = str(prefs.get("brain_mode") or "auto_8b")
        if (not prefs_exists) and str(self.desktop.options.get("llm_mode") or "").strip().lower() == "moe_35b":
            self._chat_brain_mode = "moe_35b"
        self._chat_own_seed_id = str(prefs.get("own_seed_id") or "")
        deep = bool(prefs.get("deep_think", False))
        web_s = bool(prefs.get("web_search", True))
        self.btn_deep_think.blockSignals(True)
        self.chk_web_search.blockSignals(True)
        try:
            self.btn_deep_think.setChecked(deep)
            self.chk_web_search.setChecked(web_s)
        finally:
            self.btn_deep_think.blockSignals(False)
            self.chk_web_search.blockSignals(False)
        self._refresh_model_picker_label()
        self._sync_contour_badge()

    def _save_chat_prefs(self) -> None:
        from skynet.nlu.cognitive_core_v2 import save_chat_ui_prefs

        if self.desktop.host.closed:
            return
        try:
            save_chat_ui_prefs(
                self.profile_path,
                brain_mode=self._chat_brain_mode,
                own_seed_id=self._chat_own_seed_id,
                deep_think=bool(self.btn_deep_think.isChecked()),
                web_search=bool(self.chk_web_search.isChecked()),
            )
        except (OSError, ValueError):
            pass

    def _on_deep_think_toggled(self, _checked: bool) -> None:
        self._save_chat_prefs()

    def _on_web_search_toggled(self, _checked: bool) -> None:
        self._save_chat_prefs()

    def _resolve_active_own_seed_spec(self):
        from skynet.nlu.cognitive_core_v2 import discover_own_skynet_seed_models

        seeds = discover_own_skynet_seed_models(profile_path=self.profile_path)
        if not seeds:
            return None
        if self._chat_own_seed_id:
            for sp in seeds:
                if sp.provider_id == self._chat_own_seed_id:
                    return sp
        return seeds[0]

    def _refresh_model_picker_label(self, *, compact: bool | None = None) -> None:
        if compact is None:
            compact = self.width() > 0 and self.width() < 780
        m = self._chat_brain_mode
        if m == "moe_35b":
            lbl = "35B MoE" if compact else "Эксперты · Qwen3.6-35B MoE"
        elif m == "cpu_1_7b":
            lbl = "1.7B CPU" if compact else "Эко · Qwen3-1.7B"
        elif m == "own_seed":
            sp = self._resolve_active_own_seed_spec()
            disp = sp.display_name if sp is not None else (self._chat_own_seed_id or "Skynet-Seed v0.3")
            lbl = "Skynet-Seed" if compact else f"Своя сеть · {disp}"
            if len(lbl) > 32:
                lbl = lbl[:31].rstrip() + "…"
        elif m == "proof_core":
            lbl = "Ядро" if compact else "Доказательное ядро"
        else:
            lbl = "Qwen3-8B" if compact else "Авто · Qwen3-8B"
        self.btn_model_picker.setText(lbl)

    def set_chat_brain_mode(self, mode: str, *, own_seed_id: str = "") -> None:
        norm = str(mode or "auto_8b").strip().lower()
        if norm not in ("auto_8b", "moe_35b", "cpu_1_7b", "own_seed", "proof_core"):
            norm = "auto_8b"
        self._chat_brain_mode = norm
        if norm == "own_seed":
            self._chat_own_seed_id = str(own_seed_id or "").strip()
        self._refresh_model_picker_label()
        self._sync_contour_badge()
        self._save_chat_prefs()

    def build_model_picker_menu(self) -> QMenu:
        """Build rounded dark-glass QMenu for selecting the local Cognitive Core brain."""
        from skynet.nlu.cognitive_core_v2 import discover_own_skynet_seed_models

        menu = QMenu(self)
        grp = QActionGroup(menu)
        grp.setExclusive(True)

        act_auto = menu.addAction("Авто · Qwen3-8B (в играх 1.7B CPU)")
        act_auto.setCheckable(True)
        act_auto.setChecked(self._chat_brain_mode == "auto_8b")
        act_auto.setData(("auto_8b", ""))
        grp.addAction(act_auto)
        act_auto.triggered.connect(lambda _c=False: self.set_chat_brain_mode("auto_8b"))

        act_moe = menu.addAction("Эксперты · Qwen3.6-35B-A3B (MoE)")
        act_moe.setCheckable(True)
        act_moe.setChecked(self._chat_brain_mode == "moe_35b")
        act_moe.setData(("moe_35b", ""))
        grp.addAction(act_moe)
        act_moe.triggered.connect(lambda _c=False: self.set_chat_brain_mode("moe_35b"))

        act_eco = menu.addAction("Эко · Qwen3-1.7B CPU (0 МБ VRAM)")
        act_eco.setCheckable(True)
        act_eco.setChecked(self._chat_brain_mode == "cpu_1_7b")
        act_eco.setData(("cpu_1_7b", ""))
        grp.addAction(act_eco)
        act_eco.triggered.connect(lambda _c=False: self.set_chat_brain_mode("cpu_1_7b"))

        seeds = discover_own_skynet_seed_models(profile_path=self.profile_path)
        if seeds:
            active_id = self._chat_own_seed_id or seeds[0].provider_id
            live_specs = [
                s for s in seeds if not (bool(s.meta.get("immutable_checkpoint")) or "-step" in s.provider_id)
            ]
            frozen_specs = [
                s for s in seeds if (bool(s.meta.get("immutable_checkpoint")) or "-step" in s.provider_id)
            ]

            def _add_seed_action(target_menu: QMenu, spec, *, pinned_star: bool = False) -> None:
                prefix = "★ Своя сеть · " if pinned_star else "Своя сеть · "
                act_s = target_menu.addAction(f"{prefix}{spec.display_name}")
                act_s.setCheckable(True)
                act_s.setChecked(self._chat_brain_mode == "own_seed" and active_id == spec.provider_id)
                act_s.setData(("own_seed", spec.provider_id))
                grp.addAction(act_s)
                act_s.triggered.connect(
                    lambda _c=False, sid=spec.provider_id: self.set_chat_brain_mode("own_seed", own_seed_id=sid)
                )

            for spec in live_specs:
                _add_seed_action(menu, spec, pinned_star=False)

            pinned_frozen = [s for s in frozen_specs if bool(s.meta.get("pinned", False))]
            unpinned_frozen = [s for s in frozen_specs if not bool(s.meta.get("pinned", False))]
            main_pinned = pinned_frozen[:3]
            extra_frozen = pinned_frozen[3:] + unpinned_frozen

            for spec in main_pinned:
                _add_seed_action(menu, spec, pinned_star=True)

            if len(extra_frozen) >= 1:
                sub_title = f"Снимки чекпоинтов ({len(extra_frozen)}) ▸"
                sub_menu = menu.addMenu(sub_title)
                for spec in extra_frozen:
                    _add_seed_action(sub_menu, spec, pinned_star=bool(spec.meta.get("pinned", False)))
                style_dark_menu(sub_menu)
        else:
            act_seed_empty = menu.addAction("Своя сеть · Skynet-Seed v0.3 (ожидает рождения)")
            act_seed_empty.setEnabled(False)
            act_seed_empty.setData(("own_seed", ""))

        menu.addSeparator()

        act_proof = menu.addAction("Доказательное ядро")
        act_proof.setCheckable(True)
        act_proof.setChecked(self._chat_brain_mode == "proof_core")
        act_proof.setData(("proof_core", ""))
        grp.addAction(act_proof)
        act_proof.triggered.connect(lambda _c=False: self.set_chat_brain_mode("proof_core"))

        return style_dark_menu(menu)

    def open_model_picker_menu(self) -> None:
        menu = self.build_model_picker_menu()
        self._model_menu = menu
        try:
            sh = menu.sizeHint()
            anchor = self.btn_model_picker.mapToGlobal(QPoint(0, -sh.height() - 4))
            menu.exec(anchor)
        finally:
            self._model_menu = None
            menu.deleteLater()

    def toggle_sidebar(self) -> None:
        target = not self.sidebar_panel.isVisible()
        self._sidebar_user_override = target
        self._sync_responsive_header()
        QTimer.singleShot(0, self._relayout_bubbles)

    @staticmethod
    def _format_dialog_label(ident: int, created: str, first_question: str | None = None) -> str:
        clean_q = " ".join(str(first_question or "").split()).strip()
        if not clean_q:
            return f"Диалог {ident} · {created}"
        if len(clean_q) > 26:
            raw_cut = clean_q[:26]
            if clean_q[26:27] != " " and " " in raw_cut:
                wb = raw_cut.rsplit(" ", 1)[0].rstrip(" ,.;:-—–")
                if len(wb) >= 12:
                    raw_cut = wb
            snippet = raw_cut.rstrip(" ,.;:-—–") or clean_q[:26]
            return f"«{snippet}…» · {created}"
        return f"«{clean_q}» · {created}"

    @staticmethod
    def _format_sidebar_title(ident: int, first_question: str | None = None, *, is_archive: bool = False) -> str:
        clean_q = " ".join(str(first_question or "").split()).strip()
        if clean_q:
            if len(clean_q) > 34:
                clean_q = clean_q[:33].rstrip(" ,.;:-—–") + "…"
            return f"«{clean_q}»"
        if is_archive:
            return f"Архив · {-ident}"
        return f"Диалог {ident}"

    @staticmethod
    def _format_dialog_tooltip(ident: int, created: str, first_question: str | None = None) -> str:
        clean_q = " ".join(str(first_question or "").split()).strip()
        if not clean_q:
            return f"Диалог {ident} · {created}"
        return f"{clean_q}\n{created}"

    def _sync_responsive_header(self) -> None:
        w = self.width()
        if w <= 0:
            return
        wide = w >= 760
        if self._last_width_wide is True and not wide:
            # Auto-collapse sidebar whenever shrinking below 760 px to guarantee 0 clipping on 680x520
            self._sidebar_user_override = None
        self._last_width_wide = wide
        self.contour_badge.setVisible(wide)
        if len(self.chat_example_buttons) >= 3:
            self.chat_example_buttons[2].setVisible(wide)

        show_sb = self._sidebar_user_override if self._sidebar_user_override is not None else wide
        sb_w = 0
        if show_sb:
            sb_w = 228 if w >= 860 else (192 if w >= 760 else 172)
            if self.sidebar_panel.width() != sb_w:
                self.sidebar_panel.setFixedWidth(sb_w)
            self.sidebar_panel.show()
        else:
            self.sidebar_panel.hide()
        self.btn_toggle_sidebar.setProperty("active", bool(show_sb))
        self.btn_toggle_sidebar.style().unpolish(self.btn_toggle_sidebar)
        self.btn_toggle_sidebar.style().polish(self.btn_toggle_sidebar)

        if hasattr(self, "memory_subtitle_label"):
            self.memory_subtitle_label.setText(
                "Только факты с вашего согласия (голосом, в чате или вручную). Секреты отклоняются."
                if w >= 760
                else ""
            )

        main_w = w - 32 - (sb_w + 10 if show_sb else 0)
        compact_pills = main_w < 820
        if not self._copy_dialog_feedback_active:
            self.btn_copy_dialog.setText("Копировать" if not wide else "Копировать диалог")
        self.btn_deep_think.setText("Разбор" if compact_pills else "Глубокий разбор")
        self.chk_web_search.setText("Поиск" if compact_pills else "Свежий поиск")
        self.btn_self_diag.setText("Логи" if compact_pills else "Самодиагностика")
        self._refresh_model_picker_label(compact=compact_pills)

    def _dismiss_dialog_undo_bar(self) -> None:
        self._dialog_undo_timer.stop()
        self._last_deleted_dialog = None
        self.dialog_undo_bar.hide()

    def _on_sidebar_search_changed(self, _text: str) -> None:
        self._rebuild_sidebar_list()

    def _on_sidebar_row_changed(self, row: int) -> None:
        if self._syncing_sidebar or row < 0:
            return
        item = self.sidebar_list.item(row)
        if item is None:
            return
        ident = item.data(Qt.UserRole)
        if not isinstance(ident, int):
            return
        combo_idx = self.dialogs.findData(ident)
        if combo_idx >= 0 and combo_idx != self.dialogs.currentIndex():
            self.dialogs.setCurrentIndex(combo_idx)

    def _on_sidebar_item_clicked(self, item: QListWidgetItem) -> None:
        if self._syncing_sidebar or item is None:
            return
        ident = item.data(Qt.UserRole)
        if not isinstance(ident, int):
            return
        combo_idx = self.dialogs.findData(ident)
        if combo_idx >= 0 and combo_idx != self.dialogs.currentIndex():
            self.dialogs.setCurrentIndex(combo_idx)

    def _sync_sidebar_selection(self) -> None:
        cur_id = self.dialogs.currentData()
        self._syncing_sidebar = True
        try:
            target_row = -1
            for i in range(self.sidebar_list.count()):
                it = self.sidebar_list.item(i)
                if it is not None and it.data(Qt.UserRole) == cur_id:
                    target_row = i
                    break
            if target_row >= 0:
                self.sidebar_list.setCurrentRow(target_row)
            else:
                self.sidebar_list.clearSelection()
        finally:
            self._syncing_sidebar = False

    def _rebuild_sidebar_list(self) -> None:
        """Mirror self.dialogs 1:1 into self.sidebar_list (applying live sidebar_search filter)."""
        query = " ".join(self.sidebar_search.text().lower().replace("ё", "е").split()).strip()
        live_meta: dict[int, tuple[str, str, str]] = {}
        if self.db is not None:
            try:
                for ident, created in self.db.execute("SELECT id, created FROM dialogs ORDER BY id"):
                    qs = [
                        str(r[0] or "")
                        for r in self.db.execute(
                            "SELECT question FROM turns WHERE dialog=? ORDER BY id", (ident,)
                        ).fetchall()
                    ]
                    first_q = qs[0] if qs else ""
                    live_meta[int(ident)] = (str(created), first_q, " ".join(qs))
            except sqlite3.Error:
                pass

        self._syncing_sidebar = True
        try:
            self.sidebar_list.clear()
            for row in range(self.dialogs.count()):
                ident = self.dialogs.itemData(row)
                if not isinstance(ident, int):
                    continue
                is_arch = ident in self.archive
                if is_arch:
                    created, turns_arch = self.archive[ident]
                    first_q = str(turns_arch[0][1]) if turns_arch else ""
                    all_q = " ".join(str(t[1] or "") for t in turns_arch)
                    title = self._format_sidebar_title(ident, first_q, is_archive=True)
                    subtitle = f"Архив 0.8.9 · {created}"
                    tip = f"Архив 0.8.9 · {-ident} · {created}" + (f"\n{first_q}" if first_q else "")
                else:
                    created, first_q, all_q = live_meta.get(ident, ("", "", ""))
                    title = self._format_sidebar_title(ident, first_q, is_archive=False)
                    subtitle = created or f"Диалог {ident}"
                    tip = self._format_dialog_tooltip(ident, created, first_q)

                search_blob = f"{title} {subtitle} {all_q}".lower().replace("ё", "е")
                if query and query not in search_blob:
                    continue
                item = QListWidgetItem(title)
                item.setData(Qt.UserRole, ident)
                item.setData(_SIDEBAR_SUBTITLE_ROLE, subtitle)
                item.setData(_SIDEBAR_ARCHIVE_ROLE, is_arch)
                item.setData(_SIDEBAR_SEARCH_ROLE, search_blob)
                item.setToolTip(tip)
                self.sidebar_list.addItem(item)
        finally:
            self._syncing_sidebar = False
        self._sync_sidebar_selection()

    def _refresh_dialog_item_label(self, dialog_id: int) -> None:
        if self.db is None or not isinstance(dialog_id, int) or dialog_id in self.archive:
            return
        idx = self.dialogs.findData(dialog_id)
        if idx < 0:
            return
        row = self.db.execute(
            "SELECT d.created, "
            "(SELECT t.question FROM turns t WHERE t.dialog = d.id ORDER BY t.id ASC LIMIT 1) "
            "FROM dialogs d WHERE d.id = ?",
            (dialog_id,),
        ).fetchone()
        if not row:
            return
        created, first_q = row
        label = self._format_dialog_label(dialog_id, created, first_q)
        tip = self._format_dialog_tooltip(dialog_id, created, first_q)
        self.dialogs.setItemText(idx, label)
        self.dialogs.setItemData(idx, tip, Qt.ToolTipRole)
        if idx == self.dialogs.currentIndex():
            self.dialogs.setToolTip(tip)
        self._rebuild_sidebar_list()

    def _reload_dialogs_combo(self) -> None:
        self._reloading_dialogs = True
        self.dialogs.blockSignals(True)
        try:
            self.dialogs.clear()
            self.dialog = QPersistentModelIndex()
            for ident, (created, _) in self.archive.items():
                idx = self.dialogs.count()
                arch_label = f"Архив 0.8.9 · {-ident} · {created}"
                self.dialogs.addItem(arch_label, ident)
                self.dialogs.setItemData(idx, arch_label, Qt.ToolTipRole)
            live_ids = []
            model = self.dialogs.model()
            for ident, created, first_q in self.db.execute(
                "SELECT d.id, d.created, "
                "(SELECT t.question FROM turns t WHERE t.dialog = d.id ORDER BY t.id ASC LIMIT 1) "
                "FROM dialogs d ORDER BY d.id"
            ):
                idx = self.dialogs.count()
                self.dialogs.addItem(self._format_dialog_label(ident, created, first_q), ident)
                self.dialogs.setItemData(idx, self._format_dialog_tooltip(ident, created, first_q), Qt.ToolTipRole)
                live_ids.append(ident)
            self._session.prune(live_ids)
            for row in range(self.dialogs.count()):
                ident = self.dialogs.itemData(row)
                if ident in self._session.drafts:
                    saved = self._session.load(ident)
                    model.setData(model.index(row, 0), (saved.text, saved.pending, saved.unsent), DRAFT)
        finally:
            self.dialogs.blockSignals(False)
            self._reloading_dialogs = False
        self._rebuild_sidebar_list()

    def _fill_example_question(self, text: str) -> None:
        if self._archived():
            return
        self.input.setPlainText(text)
        self.input.moveCursor(QTextCursor.End)
        self.input.setFocus()

    def _sync_empty_welcome(self) -> None:
        cnt = self.messages.count()
        show_empty = (cnt == 0) and (not self._archived())
        self.empty_welcome_card.setVisible(show_empty)
        self.btn_copy_dialog.setEnabled(cnt > 0)

    def format_current_dialog_text(self) -> str:
        blocks: list[str] = []
        for i in range(self.messages.count()):
            item = self.messages.item(i)
            bubble = self.messages.itemWidget(item) if item is not None else None
            if bubble is None:
                continue
            u_txt = str(getattr(bubble, "raw_user_text", "") or "").strip()
            badge_lbl = getattr(bubble, "model_badge_label", None)
            m_txt = str(badge_lbl.text() if badge_lbl is not None else "Доказательный контур").strip() or "Доказательный контур"
            ans_box = getattr(bubble, "raw_answer_box", None)
            a_txt = str((ans_box[0] if ans_box else "") or "").strip()
            blocks.append(f"Вы:\n{u_txt}\n\nЯдро Скайнет [{m_txt}]:\n{a_txt}")
        return ("\n---\n".join(blocks) + "\n") if blocks else ""

    def copy_current_dialog(self) -> str:
        txt = self.format_current_dialog_text()
        if not txt.strip():
            return ""
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(txt)
        self._copy_dialog_feedback_active = True
        try:
            self.btn_copy_dialog.setText("Скопировано")
            self.btn_copy_dialog.setIcon(make_icon("check", 13, "#8df5e5"))
        except RuntimeError:
            return txt

        def _restore_copy_btn() -> None:
            try:
                self._copy_dialog_feedback_active = False
                wide = self.width() <= 0 or self.width() >= 760
                self.btn_copy_dialog.setText("Копировать диалог" if wide else "Копировать")
                self.btn_copy_dialog.setIcon(make_icon("copy", 13, "#d6ebe7"))
            except RuntimeError:
                pass

        QTimer.singleShot(1500, _restore_copy_btn)
        return txt

    def _on_rows_removed(self, _parent, first: int, last: int) -> None:
        if self._reloading_dialogs:
            return
        for row in range(first, last + 1):
            ident = self.dialogs.itemData(row)
            if isinstance(ident, int) and ident >= 0:
                self._session.drop(ident)

    def _refresh_unsent_bar(self) -> None:
        if self.unsent_texts and not self._archived():
            self.unsent_label.setText(format_unsent_preview(self.unsent_texts))
            self.unsent_label.setToolTip(self.unsent_texts[0])
            self.unsent_bar.show()
        else:
            self.unsent_label.clear()
            self.unsent_label.setToolTip("")
            self.unsent_bar.hide()

    def _preserve_failed_text(self, failed_text: str) -> None:
        new_input, new_unsent = merge_unsent(self.input.toPlainText(), failed_text, self.unsent_texts)
        self.unsent_texts = new_unsent
        if new_input != self.input.toPlainText():
            self.input.setPlainText(new_input)
            self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()

    def swap_unsent_draft(self) -> None:
        if not self.unsent_texts or self._archived():
            return
        new_input, new_unsent = swap_unsent(self.input.toPlainText(), self.unsent_texts)
        self.unsent_texts = new_unsent
        self.input.setPlainText(new_input)
        self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()
        self.save_session_state()
        self.input.setFocus()

    def discard_unsent_draft(self) -> None:
        if not self.unsent_texts:
            return
        self.unsent_texts = self.unsent_texts[1:]
        self._refresh_unsent_bar()
        self.save_session_state()

    def save_session_state(self) -> None:
        if not self._initialized:
            return
        if self.dialog.isValid():
            ident = self.dialog.data(Qt.UserRole)
            if isinstance(ident, int) and ident not in self.archive:
                self._session.save(ident, self.input.toPlainText(), self.pending, self.unsent_texts)
            if isinstance(ident, int):
                self._session.current_dialog_id = ident

    def ensure_open(self) -> None:
        """Lazily open chat.sqlite3 and archive once the page is visited (closing any classic Chat dialog)."""
        from skynet.nlu.cognitive_core_v2 import load_hidden_archive_ids

        current_profile = Path(self.desktop.host.profile.path).resolve()
        if current_profile != self.profile_path:
            self.shutdown()
            self.profile_path = current_profile
            self._session = ChatSessionState.for_desktop(self.desktop, self.profile_path)
            self._load_chat_prefs()
        if self._initialized and self.db is not None:
            self._sync_contour_badge()
            self.refresh_memory_badge()
            return
        if getattr(self.desktop, "chat", None) is not None:
            try:
                self.desktop.chat.close()
                self.desktop.chat.db.close()
            except Exception:
                pass
            self.desktop.chat = None
        self._session = ChatSessionState.for_desktop(self.desktop, self.profile_path)
        self._load_chat_prefs()
        try:
            self.runtime = self.desktop.port.assets.get("chat")
            self.runtime_error = ""
        except Exception as exc:
            self.runtime = None
            self.runtime_error = f"Ресурсы Core недоступны ({type(exc).__name__})."
        self._hidden_archive_ids = load_hidden_archive_ids(self.profile_path)
        try:
            self._all_archive = old_dialogs(self.profile_path)
            self.archive = {
                k: v for k, v in self._all_archive.items() if k not in self._hidden_archive_ids
            }
            self.archive_warn.hide()
        except Exception:
            self._all_archive = {}
            self.archive = {}
            self.archive_warn.setText("Архив 0.8.9 недоступен. Проверьте копию и контрольную сумму.")
            self.archive_warn.show()
        self.db = sqlite3.connect(self.profile_path / "chat.sqlite3")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS dialogs (id INTEGER PRIMARY KEY, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, dialog INTEGER NOT NULL,
                version TEXT, implementation TEXT, snapshot TEXT, question TEXT, reply TEXT,
                state TEXT, answer TEXT, diagnostic TEXT);
            """
        )
        self._reload_dialogs_combo()
        self._initialized = True
        if self.dialogs.count() > len(self.archive):
            target = self.dialogs.count() - 1
            if self._session.current_dialog_id is not None:
                idx = self.dialogs.findData(self._session.current_dialog_id)
                if idx >= 0:
                    target = idx
            self.dialogs.setCurrentIndex(target)
            self._select_dialog()
        else:
            self.new_dialog()
        if self.runtime_error:
            self.status_label.setText(self.runtime_error)
        self._sync_contour_badge()
        self.refresh_memory_badge()

    def _archived(self) -> bool:
        return self.dialogs.currentData() in self.archive

    def _is_busy(self) -> bool:
        return self.active is not None or self._active_cognitive is not None

    def _set_busy(self, active: bool) -> None:
        has_dialog = self.dialogs.currentIndex() >= 0 and self.db is not None
        writable = has_dialog and not self._archived()
        self.input.setEnabled(writable)
        self.btn_send.setEnabled(not active and writable)
        self.btn_cancel.setEnabled(active or self.pending is not None)
        self.dialogs.setEnabled(not active)
        self.sidebar_list.setEnabled(not active)
        self.btn_model_picker.setEnabled(not active)
        self.chk_web_search.setEnabled(not active)
        self.btn_self_diag.setEnabled(not active and self.db is not None)
        # Allow deleting ANY selected dialog (including Архив 0.8.9!) when idle
        self.btn_delete_dialog.setEnabled((not active) and has_dialog)
        self.btn_restore_dialog.setEnabled(not active)
        self.btn_copy_dialog.setEnabled(self.messages.count() > 0)

    def new_dialog(self) -> None:
        self.ensure_open()
        if self.db is None:
            return
        now = datetime.now().strftime("%d.%m %H:%M")
        deleted_id = (
            self._last_deleted_dialog["dialog"][0]
            if (self._last_deleted_dialog is not None and self._last_deleted_dialog.get("kind", "live") == "live")
            else None
        )
        try:
            with self.db:
                max_row = self.db.execute("SELECT COALESCE(MAX(id), 0) FROM dialogs").fetchone()
                max_id = int(max_row[0]) if max_row else 0
                if deleted_id is not None and max_id < deleted_id:
                    ident = self.db.execute(
                        "INSERT INTO dialogs(id, created) VALUES (?, ?)",
                        (deleted_id + 1, now),
                    ).lastrowid
                else:
                    ident = self.db.execute("INSERT INTO dialogs(created) VALUES (?)", (now,)).lastrowid
        except sqlite3.Error as exc:
            self.status_label.setText(f"Не удалось создать диалог: {exc}")
            return
        self._session.drop(ident)
        tip = self._format_dialog_tooltip(ident, now, None)
        row_idx = self.dialogs.count()
        self.dialogs.addItem(self._format_dialog_label(ident, now, None), ident)
        self.dialogs.setItemData(row_idx, tip, Qt.ToolTipRole)
        self._rebuild_sidebar_list()
        self.dialogs.setCurrentIndex(row_idx)
        self.dialogs.setToolTip(tip)
        self.input.setFocus()

    def delete_current_dialog(self) -> None:
        """Atomically delete the selected live OR 0.8.9 archive dialog and show a non-blocking 10 s Undo bar."""
        from skynet.nlu.cognitive_core_v2 import save_hidden_archive_ids

        if not self._initialized or self.db is None or self._is_busy():
            return
        cur_idx = self.dialogs.currentIndex()
        if cur_idx < 0:
            return
        ident = self.dialogs.itemData(cur_idx)
        if not isinstance(ident, int):
            return

        # Archive 0.8.9 deletion: strictly hide via runtime-<profile>/chat_hidden_archive.json (0 B diff in chat-089.json!)
        if ident in self.archive:
            arch_entry = self.archive[ident]
            new_hidden = set(self._hidden_archive_ids)
            new_hidden.add(ident)
            try:
                save_hidden_archive_ids(self.profile_path, new_hidden)
            except (OSError, ValueError) as exc:
                self.status_label.setText(f"Не удалось скрыть архивный диалог: {exc}")
                return
            self._hidden_archive_ids = new_hidden
            self.archive.pop(ident, None)
            self._last_deleted_dialog = {
                "kind": "archive",
                "id": ident,
                "entry": arch_entry,
            }
            self.dialog = QPersistentModelIndex()
            self._reloading_dialogs = True
            self.dialogs.blockSignals(True)
            try:
                self.dialogs.removeItem(cur_idx)
                rem_count = self.dialogs.count()
                nearest = min(cur_idx, rem_count - 1) if rem_count > 0 else -1
                if nearest >= 0:
                    self.dialogs.setCurrentIndex(nearest)
            finally:
                self.dialogs.blockSignals(False)
                self._reloading_dialogs = False

            self._rebuild_sidebar_list()
            if nearest >= 0:
                self._select_dialog()
            else:
                self.new_dialog()

            self.dialog_undo_label.setText("Архивный диалог удалён.")
            self.dialog_undo_bar.show()
            self._dialog_undo_timer.start(10_000)
            return

        # Live chat.sqlite3 dialog deletion
        try:
            dlg_row = self.db.execute("SELECT id, created FROM dialogs WHERE id=?", (ident,)).fetchone()
            if dlg_row is None:
                return
            turn_rows = list(
                self.db.execute(
                    "SELECT id, dialog, version, implementation, snapshot, question, reply, state, answer, diagnostic "
                    "FROM turns WHERE dialog=? ORDER BY id",
                    (ident,),
                ).fetchall()
            )
            draft_snapshot = (self.input.toPlainText(), self.pending, tuple(self.unsent_texts))
            with self.db:
                self.db.execute("DELETE FROM turns WHERE dialog=?", (ident,))
                self.db.execute("DELETE FROM dialogs WHERE id=?", (ident,))
        except sqlite3.Error as exc:
            self.status_label.setText(f"Не удалось удалить диалог: {exc}")
            return

        self._last_deleted_dialog = {
            "kind": "live",
            "dialog": (int(dlg_row[0]), str(dlg_row[1])),
            "turns": [tuple(r) for r in turn_rows],
            "draft": draft_snapshot,
        }
        self._session.drop(ident)
        self.dialog = QPersistentModelIndex()
        self.pending = None
        self.unsent_texts = ()
        self.input.clear()
        self._refresh_unsent_bar()

        self._reloading_dialogs = True
        self.dialogs.blockSignals(True)
        try:
            self.dialogs.removeItem(cur_idx)
            live_indices = [
                i
                for i in range(self.dialogs.count())
                if isinstance(self.dialogs.itemData(i), int) and self.dialogs.itemData(i) not in self.archive
            ]
            nearest = (
                min(live_indices, key=lambda i: (abs(i - cur_idx), 0 if i < cur_idx else 1))
                if live_indices
                else -1
            )
            if nearest >= 0:
                self.dialogs.setCurrentIndex(nearest)
        finally:
            self.dialogs.blockSignals(False)
            self._reloading_dialogs = False

        self._rebuild_sidebar_list()
        if nearest >= 0:
            self._select_dialog()
        else:
            self.new_dialog()

        self.dialog_undo_label.setText("Диалог удалён.")
        self.dialog_undo_bar.show()
        self._dialog_undo_timer.start(10_000)

    def restore_deleted_dialog(self) -> None:
        """Atomically restore the last deleted live OR 0.8.9 archive dialog 1:1."""
        from skynet.nlu.cognitive_core_v2 import save_hidden_archive_ids

        if not self._initialized or self.db is None or self._is_busy():
            return
        snap = self._last_deleted_dialog
        if snap is None:
            self._dismiss_dialog_undo_bar()
            return
        self.save_session_state()

        if snap.get("kind") == "archive":
            arch_id = int(snap["id"])
            entry = snap["entry"]
            new_hidden = set(self._hidden_archive_ids)
            new_hidden.discard(arch_id)
            try:
                save_hidden_archive_ids(self.profile_path, new_hidden)
            except (OSError, ValueError) as exc:
                self.status_label.setText(f"Не удалось восстановить архивный диалог: {exc}")
                return
            self._hidden_archive_ids = new_hidden
            # Restore archive dict in deterministic original order
            if self._all_archive:
                self.archive = {
                    k: v for k, v in self._all_archive.items() if k not in self._hidden_archive_ids
                }
            if arch_id not in self.archive:
                self.archive[arch_id] = entry
            self._session.current_dialog_id = arch_id
            self._dismiss_dialog_undo_bar()
            self._reload_dialogs_combo()
            target_idx = self.dialogs.findData(arch_id)
            if target_idx >= 0:
                self.dialogs.blockSignals(True)
                try:
                    self.dialogs.setCurrentIndex(target_idx)
                finally:
                    self.dialogs.blockSignals(False)
                self._select_dialog()
            self.status_label.setText("Архивный диалог восстановлен.")
            return

        dlg_id, dlg_created = snap["dialog"]
        turns = snap["turns"]
        draft_text, draft_pending, draft_unsent = snap["draft"]
        try:
            with self.db:
                self.db.execute("INSERT INTO dialogs(id, created) VALUES (?, ?)", (dlg_id, dlg_created))
                if turns:
                    existing_tids = {r[0] for r in self.db.execute("SELECT id FROM turns").fetchall()}
                    for t in turns:
                        if t[0] not in existing_tids:
                            self.db.execute(
                                "INSERT INTO turns(id, dialog, version, implementation, snapshot, question, "
                                "reply, state, answer, diagnostic) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                t,
                            )
                        else:
                            self.db.execute(
                                "INSERT INTO turns(dialog, version, implementation, snapshot, question, "
                                "reply, state, answer, diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                                t[1:],
                            )
        except sqlite3.Error as exc:
            self.status_label.setText(f"Не удалось восстановить диалог: {exc}")
            return

        self._session.save(dlg_id, draft_text, draft_pending, draft_unsent)
        self._session.current_dialog_id = dlg_id
        self._dismiss_dialog_undo_bar()
        self._reload_dialogs_combo()

        target_idx = self.dialogs.findData(dlg_id)
        if target_idx >= 0:
            self.dialogs.blockSignals(True)
            try:
                self.dialogs.setCurrentIndex(target_idx)
            finally:
                self.dialogs.blockSignals(False)
            self._select_dialog()
            self.save_session_state()
        self.status_label.setText("Диалог восстановлен.")

    def _select_dialog(self) -> None:
        if not self._initialized or self.db is None:
            return
        model = self.dialogs.model()
        current = model.index(self.dialogs.currentIndex(), 0)
        if self.dialog.isValid() and self.dialog == current:
            self._sync_sidebar_selection()
            return
        self.stop_worker()
        if self.dialog.isValid() and self.dialog.data(Qt.UserRole) not in self.archive:
            prev_id = self.dialog.data(Qt.UserRole)
            model.setData(self.dialog, (self.input.toPlainText(), self.pending, self.unsent_texts), DRAFT)
            self._session.save(prev_id, self.input.toPlainText(), self.pending, self.unsent_texts)
        self.dialog = QPersistentModelIndex(current)
        self.messages.clear()
        self._sync_empty_welcome()
        self._show_details(None)
        cur_tip = str(current.data(Qt.ToolTipRole) or "") if current.isValid() else ""
        self.dialogs.setToolTip(cur_tip)
        saved = current.data(DRAFT)
        if saved is None and current.isValid():
            cur_id = current.data(Qt.UserRole)
            if isinstance(cur_id, int) and cur_id in self._session.drafts:
                loaded = self._session.load(cur_id)
                saved = (loaded.text, loaded.pending, loaded.unsent)
        if saved and len(saved) == 3:
            text, self.pending, self.unsent_texts = saved
        elif saved:
            text, self.pending = saved
            self.unsent_texts = ()
        else:
            text, self.pending, self.unsent_texts = "", None, ()
        self.input.setPlainText(text)
        if saved:
            model.setData(current, None, DRAFT)
        self.input.moveCursor(QTextCursor.End)
        self._refresh_unsent_bar()
        self._set_busy(False)
        self._sync_sidebar_selection()
        if not current.isValid():
            return
        cur_id = self.dialogs.currentData()
        if isinstance(cur_id, int):
            self._session.current_dialog_id = cur_id
        if self._archived():
            for key, question, reply, state, answer, public in self.archive[cur_id][1]:
                self._append_bubble_item(
                    (key, public),
                    question,
                    answer,
                    header_core=f"Архив Ядра · {state}",
                    model_badge="Архив 0.8.9",
                    user_reply=reply,
                    select=False,
                )
            self.messages.setCurrentRow(self.messages.count() - 1)
            self._sync_empty_welcome()
            self.status_label.setText("Архив только для чтения. Ответы не проверялись повторно.")
            return
        for row in self.db.execute(
            "SELECT id,question,reply,answer,version,implementation,snapshot,diagnostic FROM turns WHERE dialog=? ORDER BY id",
            (cur_id,),
        ):
            tid, q_txt, rep_txt, ans_txt, ver, impl, snap, diag_raw = row
            badge = self._infer_turn_badge(ver, impl, snap, diag_raw)
            is_cog_md = self._is_cognitive_markdown_turn(ver, diag_raw, badge)
            web_doms = self._extract_turn_web_domains(diag_raw)
            pred_intent = self._extract_turn_predicted_intent(diag_raw)
            self._add_message(
                tid,
                q_txt,
                rep_txt,
                ans_txt,
                model_badge=badge,
                rich_markdown=is_cog_md,
                web_domains=web_doms,
                predicted_intent=pred_intent,
            )
        self._sync_empty_welcome()
        self.status_label.setText(
            self.runtime_error or ("Ожидается ответ на уточнение" if self.pending else "Готов к вопросу")
        )

    @staticmethod
    def _extract_turn_predicted_intent(diag_raw) -> str:
        if not diag_raw:
            return ""
        try:
            doc = json.loads(diag_raw)
            if isinstance(doc, dict):
                return str(doc.get("predicted_intent") or "").strip()
        except Exception:
            pass
        return ""

    @staticmethod
    def _extract_turn_web_domains(diag_raw) -> tuple[str, ...]:
        if not diag_raw:
            return ()
        try:
            doc = json.loads(diag_raw)
            if isinstance(doc, dict) and isinstance(doc.get("web_domains"), list):
                return tuple(str(d).strip() for d in doc["web_domains"] if str(d).strip())
        except Exception:
            pass
        return ()

    @staticmethod
    def _is_cognitive_markdown_turn(version, diag_raw, badge: str) -> bool:
        if badge in ("Доказательный контур", "Архив 0.8.9"):
            return False
        if str(version or "") == "cognitive-v2":
            return True
        if diag_raw:
            try:
                doc = json.loads(diag_raw)
                if isinstance(doc, dict) and doc.get("mode") == "cognitive_v2":
                    return True
            except Exception:
                pass
        return False

    @staticmethod
    def _infer_turn_badge(version, implementation, snapshot, diag_raw) -> str:
        if diag_raw:
            try:
                doc = json.loads(diag_raw)
                if isinstance(doc, dict) and doc.get("mode") == "cognitive_v2":
                    b = str(doc.get("badge_label") or "").strip()
                    if b:
                        return b
            except Exception:
                pass
        if str(version or "") == "cognitive-v2":
            impl_s = str(implementation or "")
            if impl_s == "moe_35b":
                return "Qwen3.6-35B MoE"
            if impl_s == "cuda_8b":
                return "Qwen3-8B"
            if impl_s == "cpu_1_7b":
                return "Qwen3-1.7B Эко"
            if impl_s == "own_seed":
                return "Skynet-Seed v0.1 · Своя сеть"
            if impl_s == "self_diag_offline":
                return "Самодиагностика"
            if snapshot:
                return str(snapshot)
        return "Доказательный контур"

    def _on_details_toggled(self, checked: bool) -> None:
        self.tabs.setVisible(checked)
        self.toggle_details.setText("Доказательство и сертификат")
        self.toggle_details.setIcon(
            make_icon("chevron_down" if checked else "chevron_right", 13, "#9af8e8" if checked else "#d6ebe7")
        )
        self._relayout_bubbles()
        QTimer.singleShot(0, self._relayout_bubbles)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_contour_badge()
        self._sync_responsive_header()
        QTimer.singleShot(0, self._relayout_bubbles)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_responsive_header()

    def eventFilter(self, watched, event) -> bool:
        et = event.type()
        if watched is self.messages.viewport() and et == QEvent.Resize:
            self._relayout_bubbles()
        elif et == QEvent.Wheel and watched is not self.messages:
            if isinstance(watched, QWidget) and (
                watched is self.messages.viewport() or self.messages.isAncestorOf(watched)
            ):
                if self.messages.scroll_wheel_pixels(event):
                    return True
        return super().eventFilter(watched, event)

    @staticmethod
    def _measure_bubble_label_height(lbl: QLabel | None, avail_w: int) -> int:
        if lbl is None or not lbl.text():
            return 0
        eff_w = max(48, int(avail_w))
        lbl.ensurePolished()
        h_qt = lbl.heightForWidth(eff_w) if lbl.hasHeightForWidth() else lbl.sizeHint().height()
        doc = QTextDocument()
        doc.setDefaultFont(lbl.font())
        doc.setDocumentMargin(0.0)
        if lbl.textFormat() == Qt.RichText:
            doc.setHtml(lbl.text())
        else:
            doc.setPlainText(lbl.text())
        doc.setTextWidth(float(max(40, eff_w - 4)))
        h_doc = int(math.ceil(doc.size().height())) + 6
        return max(18, int(h_qt), h_doc)

    def _size_bubble_item_for_viewport_w(self, item: QListWidgetItem, bubble: QWidget, vw: int) -> None:
        target_w = max(240, vw - 16) if vw > 60 else 540
        # container margins (2+2) + frame borders (1+1) + frame layout margins (10+10) = 26 px
        avail_text_w = max(96, target_w - 26)
        bubble.ensurePolished()
        for child in bubble.findChildren(QWidget):
            child.ensurePolished()
        for attr_name in ("user_body_label", "reply_body_label", "answer_label", "web_sources_label"):
            lbl = getattr(bubble, attr_name, None)
            if isinstance(lbl, QLabel):
                if lbl.isHidden() and attr_name == "web_sources_label":
                    lbl.setMinimumHeight(0)
                else:
                    lbl.setMinimumHeight(self._measure_bubble_label_height(lbl, avail_text_w))
        bubble.setMinimumHeight(0)
        bubble.setFixedWidth(target_w)
        lay = bubble.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()
            h_w = lay.heightForWidth(target_w) if lay.hasHeightForWidth() else -1
            h = max(h_w, lay.sizeHint().height(), lay.minimumSize().height())
        else:
            h = max(bubble.sizeHint().height(), bubble.minimumSizeHint().height())
        h = max(68, int(h) + 6)
        bubble.setMinimumHeight(h)
        bubble.resize(target_w, h)
        item.setSizeHint(QSize(target_w, h + 6))

    def _size_bubble_item(self, item: QListWidgetItem, bubble: QWidget) -> None:
        vw_before = self.messages.viewport().width()
        self._size_bubble_item_for_viewport_w(item, bubble, vw_before)
        if not self._in_relayout_bubbles and vw_before > 60:
            self.messages.updateGeometries()
            vw_after = self.messages.viewport().width()
            if vw_after > 60 and vw_after != vw_before:
                self._relayout_bubbles()

    def _relayout_bubbles(self) -> None:
        if self._in_relayout_bubbles:
            return
        self._in_relayout_bubbles = True
        try:
            vw1 = self.messages.viewport().width()
            for i in range(self.messages.count()):
                item = self.messages.item(i)
                w = self.messages.itemWidget(item)
                if w is not None:
                    self._size_bubble_item_for_viewport_w(item, w, vw1)
            if vw1 > 60 and self.messages.count() > 0:
                self.messages.updateGeometries()
                vw2 = self.messages.viewport().width()
                if vw2 > 60 and vw2 != vw1:
                    for i in range(self.messages.count()):
                        item = self.messages.item(i)
                        w = self.messages.itemWidget(item)
                        if w is not None:
                            self._size_bubble_item_for_viewport_w(item, w, vw2)
                    self.messages.updateGeometries()
        finally:
            self._in_relayout_bubbles = False

    @staticmethod
    def _format_intent_caption_ru(intent_tag: str) -> str:
        clean_it = str(intent_tag or "").strip()
        if not clean_it:
            return ""
        from skynet.nlu.skynet_seed_curriculum_v2 import INTENT_LABELS_RU

        ru_lbl = INTENT_LABELS_RU.get(clean_it)
        if ru_lbl:
            return f"Намерение: {clean_it} · {ru_lbl}"
        return f"Намерение: {clean_it}"

    def _build_message_bubble(
        self,
        user_text: str,
        answer_text: str,
        *,
        header_core: str = "Ядро Скайнет",
        model_badge: str = "Доказательный контур",
        user_reply: str | None = None,
        rich_markdown: bool = False,
        web_domains: tuple[str, ...] | list[str] = (),
        predicted_intent: str = "",
    ) -> QWidget:
        container = QWidget(self.messages)
        cl = QVBoxLayout(container)
        cl.setContentsMargins(2, 2, 2, 2)
        cl.setSpacing(6)

        user_frame = QFrame(container)
        user_frame.setObjectName("ChatBubbleUser")
        user_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        ul = QVBoxLayout(user_frame)
        ul.setContentsMargins(10, 8, 10, 8)
        ul.setSpacing(3)
        u_cap = QLabel("Вы", user_frame)
        u_cap.setTextFormat(Qt.PlainText)
        u_cap.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        u_cap.setStyleSheet("color:#8df5e5;font-size:11px;font-weight:600;border:none;background:transparent;")
        u_body = QLabel(str(user_text), user_frame)
        u_body.setTextFormat(Qt.PlainText)
        u_body.setWordWrap(True)
        u_body.setMargin(0)
        u_body.setContentsMargins(0, 0, 0, 0)
        u_body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        u_body.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        u_body.setStyleSheet("color:#eaf4f2;font-size:12.5px;border:none;background:transparent;")
        ul.addWidget(u_cap)
        ul.addWidget(u_body)
        r_body: QLabel | None = None
        if user_reply is not None:
            r_cap = QLabel("Уточнение", user_frame)
            r_cap.setTextFormat(Qt.PlainText)
            r_cap.setStyleSheet("color:#ffd27a;font-size:11px;font-weight:600;margin-top:3px;border:none;background:transparent;")
            r_body = QLabel(str(user_reply), user_frame)
            r_body.setTextFormat(Qt.PlainText)
            r_body.setWordWrap(True)
            r_body.setMargin(0)
            r_body.setContentsMargins(0, 0, 0, 0)
            r_body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            r_body.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            r_body.setStyleSheet("color:#eaf4f2;font-size:12.5px;border:none;background:transparent;")
            ul.addWidget(r_cap)
            ul.addWidget(r_body)
        cl.addWidget(user_frame)

        core_frame = QFrame(container)
        core_frame.setObjectName("ChatBubbleCore")
        core_frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        kl = QVBoxLayout(core_frame)
        kl.setContentsMargins(10, 8, 10, 8)
        kl.setSpacing(5)
        k_top = QHBoxLayout()
        k_top.setSpacing(6)
        k_cap = QLabel(header_core, core_frame)
        k_cap.setTextFormat(Qt.PlainText)
        k_cap.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        k_cap.setStyleSheet("color:#9ab3ae;font-size:11px;font-weight:600;border:none;background:transparent;")
        clean_badge = str(model_badge or "").replace("Core 0.53", "Доказательный контур").strip()
        k_badge = QLabel(clean_badge or "Доказательный контур", core_frame)
        k_badge.setObjectName("ChatModelBadge")
        k_badge.setTextFormat(Qt.PlainText)
        k_badge.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)

        from skynet.nlu.cognitive_core_v2 import strip_assistant_self_prefix_v2

        use_rich = bool(rich_markdown)
        initial_plain = strip_assistant_self_prefix_v2(str(answer_text)) if use_rich else str(answer_text)
        answer_box = [initial_plain]
        btn_copy = QPushButton("Копировать ответ", core_frame)
        btn_copy.setFocusPolicy(Qt.NoFocus)
        btn_copy.setCursor(Qt.PointingHandCursor)
        btn_copy.setMinimumHeight(24)
        btn_copy.setStyleSheet("padding: 3px 9px; font-size: 11px;")

        def _copy_answer(_checked=False, box=answer_box, btn=btn_copy) -> None:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(box[0])
            try:
                btn.setText("Скопировано")
            except RuntimeError:
                return

            def _restore(b=btn) -> None:
                try:
                    b.setText("Копировать ответ")
                except RuntimeError:
                    pass

            QTimer.singleShot(1500, _restore)

        btn_copy.clicked.connect(_copy_answer)
        k_top.addWidget(k_cap)
        k_top.addWidget(k_badge)
        k_top.addStretch(1)
        k_top.addWidget(btn_copy)
        kl.addLayout(k_top)

        k_intent = QLabel("", core_frame)
        k_intent.setObjectName("ChatIntentBadge")
        k_intent.setTextFormat(Qt.PlainText)
        k_intent.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        k_intent.setStyleSheet(
            "color:#8df5e5; background-color:rgba(40, 196, 171, 24); "
            "border:1px solid rgba(74, 224, 202, 72); border-radius:6px; "
            "padding:2px 8px; font-size:11px; font-weight:600;"
        )
        init_intent_txt = self._format_intent_caption_ru(predicted_intent)
        if init_intent_txt:
            k_intent.setText(init_intent_txt)
        else:
            k_intent.hide()
        kl.addWidget(k_intent)

        k_body = QLabel(
            render_chat_markdown_html_v2(initial_plain) if use_rich else initial_plain,
            core_frame,
        )
        k_body.setTextFormat(Qt.RichText if use_rich else Qt.PlainText)
        k_body.setWordWrap(True)
        k_body.setMargin(0)
        k_body.setContentsMargins(0, 0, 0, 0)
        k_body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        k_body.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        k_body.setStyleSheet("color:#eaf4f2;font-size:12.5px;border:none;background:transparent;")
        kl.addWidget(k_body)

        k_sources = QLabel("", core_frame)
        k_sources.setObjectName("ChatWebSourcesLabel")
        k_sources.setTextFormat(Qt.PlainText)
        k_sources.setWordWrap(True)
        clean_doms = [str(d).strip() for d in (web_domains or ()) if str(d).strip()]
        if clean_doms:
            k_sources.setText(f"Источники: {', '.join(clean_doms)}")
        else:
            k_sources.hide()
        kl.addWidget(k_sources)
        cl.addWidget(core_frame)

        def _set_answer(new_txt: str, new_badge: str | None = None, new_domains=None, new_intent: str | None = None) -> None:
            plain = strip_assistant_self_prefix_v2(str(new_txt)) if use_rich else str(new_txt)
            answer_box[0] = plain
            k_body.setText(render_chat_markdown_html_v2(plain) if use_rich else plain)
            if new_badge:
                k_badge.setText(str(new_badge).replace("Core 0.53", "Доказательный контур"))
            if new_intent is not None:
                it_cap = self._format_intent_caption_ru(new_intent)
                if it_cap:
                    k_intent.setText(it_cap)
                    k_intent.show()
                else:
                    k_intent.clear()
                    k_intent.hide()
            if new_domains is not None:
                doms = [str(d).strip() for d in new_domains if str(d).strip()]
                if doms:
                    k_sources.setText(f"Источники: {', '.join(doms)}")
                    k_sources.show()
                else:
                    k_sources.clear()
                    k_sources.hide()

        container.btn_copy = btn_copy  # type: ignore[attr-defined]
        container.user_body_label = u_body  # type: ignore[attr-defined]
        container.reply_body_label = r_body  # type: ignore[attr-defined]
        container.answer_label = k_body  # type: ignore[attr-defined]
        container.web_sources_label = k_sources  # type: ignore[attr-defined]
        container.model_badge_label = k_badge  # type: ignore[attr-defined]
        container.intent_badge_label = k_intent  # type: ignore[attr-defined]
        container.set_answer_text = _set_answer  # type: ignore[attr-defined]
        container.raw_answer_box = answer_box  # type: ignore[attr-defined]
        container.raw_user_text = (  # type: ignore[attr-defined]
            f"{user_text}\nУточнение: {user_reply}" if user_reply is not None else str(user_text)
        )
        container.installEventFilter(self)
        for child_w in container.findChildren(QWidget):
            child_w.installEventFilter(self)
        return container

    def _append_bubble_item(
        self,
        data,
        user_text: str,
        answer_text: str,
        *,
        header_core: str = "Ядро Скайнет",
        model_badge: str = "Доказательный контур",
        user_reply: str | None = None,
        select: bool = False,
        rich_markdown: bool = False,
        web_domains: tuple[str, ...] | list[str] = (),
        predicted_intent: str = "",
    ) -> QListWidgetItem:
        item = QListWidgetItem("")
        item.setData(Qt.UserRole, data)
        bubble = self._build_message_bubble(
            user_text,
            answer_text,
            header_core=header_core,
            model_badge=model_badge,
            user_reply=user_reply,
            rich_markdown=rich_markdown,
            web_domains=web_domains,
            predicted_intent=predicted_intent,
        )
        self.messages.addItem(item)
        self.messages.setItemWidget(item, bubble)
        self._size_bubble_item(item, bubble)
        self._sync_empty_welcome()
        QTimer.singleShot(0, self._relayout_bubbles)
        if select:
            self.messages.setCurrentItem(item)
            self.messages.scrollToBottom()
        return item

    def _add_message(
        self,
        ident,
        question,
        reply,
        answer,
        *,
        model_badge: str = "Доказательный контур",
        rich_markdown: bool = False,
        web_domains: tuple[str, ...] | list[str] = (),
        predicted_intent: str = "",
    ) -> None:
        self._append_bubble_item(
            ident,
            question if reply is None else reply,
            answer,
            header_core="Ядро Скайнет",
            model_badge=model_badge,
            user_reply=None,
            select=True,
            rich_markdown=rich_markdown,
            web_domains=web_domains,
            predicted_intent=predicted_intent,
        )

    def _show_details(self, item, previous=None) -> None:
        values = [None] * 4
        if item and self._archived():
            key, public = item.data(Qt.UserRole)
            values = [f"Архив 0.8.9 · сообщение {key}. Ответ не проверялся повторно.", None, None, public]
        elif item and self.db is not None:
            row_id = item.data(Qt.UserRole)
            if isinstance(row_id, int):
                row = self.db.execute("SELECT diagnostic FROM turns WHERE id=?", (row_id,)).fetchone()
                if row and row[0]:
                    try:
                        doc = json.loads(row[0])
                    except Exception:
                        doc = None
                    if isinstance(doc, dict) and doc.get("mode") == "cognitive_v2":
                        values = [
                            doc.get("interpretation"),
                            doc.get("canonical"),
                            doc.get("premises"),
                            doc.get("proof"),
                        ]
                    else:
                        values = saved_core_details(row[0])
        for page, value in zip(self.pages, values):
            page.setPlainText(
                value
                if isinstance(value, str)
                else "—"
                if value is None
                else json.dumps(value, ensure_ascii=False, indent=2)
            )

    def _matches_active(self, process, req_id=None) -> bool:
        if not self.active or self.active[0] is not process or self.db is None:
            return False
        meta = self.active[5]
        if req_id is not None and meta["req_id"] != req_id:
            return False
        return meta["profile"] == self.profile_path and meta["dialog_id"] == self.dialogs.currentData()

    def _should_use_proof_core_qprocess(self) -> bool:
        """Transparent QProcess route for proof_core, strict_lab, llm_mode=='off', mocked QProcess, or missing runtime."""
        if self.pending is not None:
            return True
        if self._chat_brain_mode == "proof_core":
            return True
        if getattr(self.desktop.host, "policy", "strict_lab") == "strict_lab":
            return True
        llm_mode = str(self.desktop.options.get("llm_mode") or "auto_hybrid").strip().lower()
        if llm_mode == "off":
            return True
        if QProcess.start is not _ORIG_QPROCESS_START:
            return True
        if getattr(self.desktop, "smoke", False):
            shell = getattr(self.desktop, "modern_shell", None)
            if not (
                getattr(self, "_allow_cognitive_in_smoke", False)
                or (shell is not None and getattr(shell, "_allow_cognitive_in_smoke", False))
            ):
                return True
        cog = self._cognitive_client()
        if cog is not None and hasattr(cog, "set_profile_path"):
            cog.set_profile_path(self.profile_path)
        if cog is None or not cog.is_available():
            return True
        return False

    def _configured_ctx_size(self) -> int:
        raw_opt = self.desktop.options.get("llm_ctx_size")
        if type(raw_opt) is int and raw_opt in (4096, 16384, 32768):
            return raw_opt
        cog = self._cognitive_client()
        if cog is not None and hasattr(cog, "context_size"):
            try:
                c_val = int(cog.context_size)
                if c_val > 0:
                    return c_val
            except Exception:
                pass
        from skynet.nlu.tts_local_v2 import load_voice_prefs

        vp = load_voice_prefs(None if self.desktop.host.closed else self.profile_path)
        raw_vp = vp.get("llm_ctx_size", 4096)
        return raw_vp if type(raw_vp) is int else 4096

    def effective_history_limits(self) -> tuple[int, int]:
        """Return `(max_turns, max_chars)` scaled proportionally to `llm_ctx_size` (`4096 / 16384 / 32768`)."""
        ctx = self._configured_ctx_size()
        llm_mode = str(self.desktop.options.get("llm_mode") or "auto_hybrid").strip().lower()
        if self._chat_brain_mode == "cpu_1_7b" or llm_mode == "cpu_eco":
            ctx = min(ctx, 8192)
        if ctx >= 32768:
            return (80, 60000)
        if ctx >= 16384:
            return (40, 28000)
        if ctx >= 8192:
            return (20, 12000)
        return (10, 6000)

    def _collect_dialog_history(
        self,
        dialog_id: int,
        *,
        limit_turns: int | None = None,
        max_chars: int | None = None,
    ) -> list[dict[str, str]]:
        if self.db is None:
            return []
        def_turns, def_chars = self.effective_history_limits()
        turns_cap = max(1, int(limit_turns if limit_turns is not None else def_turns))
        chars_cap = max(1200, int(max_chars if max_chars is not None else def_chars))
        rows = list(
            self.db.execute(
                "SELECT question, reply, answer FROM turns WHERE dialog=? ORDER BY id DESC LIMIT ?",
                (dialog_id, turns_cap),
            ).fetchall()
        )
        rows.reverse()
        hist: list[dict[str, str]] = []
        for q_txt, rep_txt, ans_txt in rows:
            u = str(rep_txt if rep_txt is not None else q_txt or "").strip()
            a = str(ans_txt or "").strip()
            if u:
                hist.append({"role": "user", "content": u})
            if a:
                hist.append({"role": "assistant", "content": a})
        max_msgs = turns_cap * 2
        if len(hist) > max_msgs:
            hist = hist[-max_msgs:]
        kept_rev: list[dict[str, str]] = []
        used_chars = 0
        for msg in reversed(hist):
            c_len = len(msg["content"])
            if kept_rev and len(kept_rev) >= 2 and (used_chars + c_len) > chars_cap:
                break
            kept_rev.append(msg)
            used_chars += c_len
        kept_rev.reverse()
        return kept_rev

    def _collect_self_diag_ctx(self) -> dict:
        from skynet.nlu.self_diag_v2 import collect_flight_recorder_context_v2

        shell = getattr(self.desktop, "modern_shell", None)
        hw_snap = shell._build_live_hw_diag_snapshot() if (shell is not None and hasattr(shell, "_build_live_hw_diag_snapshot")) else {}
        return collect_flight_recorder_context_v2(self.profile_path, live_hw_snapshot=hw_snap)

    def run_self_diagnosis(self) -> None:
        """Trigger read-only 4-log Flight Recorder self-diagnosis (Cognitive Core v2 or deterministic offline report)."""
        from skynet.nlu.self_diag_v2 import format_offline_self_diagnosis_ru

        self.ensure_open()
        if self._is_busy() or self.db is None:
            return
        if self._archived() or not self.dialog.isValid():
            self.new_dialog()
        prompt_q = "Проверь свои логи и проведи самодиагностику систем."
        if not self._should_use_proof_core_qprocess():
            self._submit_cognitive(prompt_q, forced_diag=True)
            return

        # Deterministic offline report when llm_mode == 'off', proof_core, or runtime unavailable
        dialog_id = self.dialogs.currentData()
        if not isinstance(dialog_id, int) or dialog_id in self.archive:
            return
        ctx = self._collect_self_diag_ctx()
        answer = format_offline_self_diagnosis_ru(ctx, voice_concise=False)
        passport = {
            "mode": "cognitive_v2",
            "badge_label": "Самодиагностика",
            "interpretation": (
                f"Офлайн-самодиагностика Flight Recorder (read-only)\n"
                f"Дата: {ctx.get('day')} · сбоев system_health: {ctx.get('health_error_count', 0)}"
            ),
            "canonical": prompt_q,
            "premises": "Прочитанные источники (read-only):\n" + "\n".join(ctx.get("sources") or ["(журналы пусты)"]),
            "proof": ctx.get("sanitized_prompt_context") or answer,
        }
        try:
            with self.db:
                row = self.db.execute(
                    "INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                    "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        dialog_id,
                        "cognitive-v2",
                        "self_diag_offline",
                        "Самодиагностика",
                        prompt_q,
                        None,
                        "self_diag",
                        answer,
                        json.dumps(passport, ensure_ascii=False),
                    ),
                )
            self._add_message(
                row.lastrowid,
                prompt_q,
                None,
                answer,
                model_badge="Самодиагностика",
                rich_markdown=True,
            )
            self._refresh_dialog_item_label(dialog_id)
            self.status_label.setText("Самодиагностика завершена (офлайн)")
        except sqlite3.Error as exc:
            self.status_label.setText(f"Ошибка записи самодиагностики: {exc}")

    def _try_handle_chat_memory_command(self, text: str) -> bool:
        """Handle explicit owner memory commands («запомни…», «что ты помнишь», «забудь…») in chat."""
        if getattr(self.desktop.host, "policy", "strict_lab") == "strict_lab":
            return False
        if QProcess.start is not _ORIG_QPROCESS_START:
            return False
        if self.db is None or self._archived():
            return False
        from skynet.nlu.cognitive_memory_v2 import format_memory_list_reply_ru, parse_memory_command_v2

        cmd = parse_memory_command_v2(text)
        if cmd is None:
            return False
        dialog_id = self.dialogs.currentData()
        if not isinstance(dialog_id, int) or dialog_id in self.archive:
            return False

        store = self._memory_store()
        if cmd.action == "remember":
            fact, err = store.add_fact(cmd.payload, source="chat", origin_quote=text)
            if fact is not None:
                answer = f"Запомнила: {fact.fact_text}"
                status_txt = "Факт сохранён в долговременной памяти"
            else:
                answer = err or "Не удалось сохранить факт в памяти."
                status_txt = "Сохранение отклонено фильтром безопасности"
        elif cmd.action == "list":
            facts = store.list_facts()
            answer = format_memory_list_reply_ru(facts, concise_voice=False)
            status_txt = f"В памяти {len(facts)} фактов"
        else:
            if not cmd.payload:
                answer = "Уточните, какой именно факт нужно забыть, или удалите его в разделе «Память»."
                status_txt = "Уточните факт для удаления"
            else:
                removed = store.forget_matching(cmd.payload)
                if removed is not None:
                    shell = getattr(self.desktop, "modern_shell", None)
                    lp = getattr(shell, "learning_page", None) if shell is not None else None
                    if lp is not None and hasattr(lp, "show_memory_undo_banner"):
                        lp.show_memory_undo_banner(removed)
                    answer = f"Забыла факт: {removed.fact_text}. Его можно вернуть во вкладке «Обучение»."
                    status_txt = "Факт удалён из памяти"
                else:
                    answer = "Не нашла подходящего факта в долговременной памяти."
                    status_txt = "Подходящий факт не найден"

        passport = {
            "mode": "cognitive_v2",
            "badge_label": "Память Ядра",
            "interpretation": f"Команда долговременной памяти: {cmd.action}",
            "canonical": text,
            "premises": f"Хранилище: runtime-*/cognitive_memory.sqlite3 (R42-изолировано, строго по согласию владельца).",
            "proof": answer,
        }
        try:
            with self.db:
                row = self.db.execute(
                    "INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                    "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        dialog_id,
                        "cognitive-v2",
                        "cognitive_memory_v2",
                        "Память Ядра",
                        text,
                        None,
                        "memory",
                        answer,
                        json.dumps(passport, ensure_ascii=False),
                    ),
                )
            self._add_message(
                row.lastrowid,
                text,
                None,
                answer,
                model_badge="Память Ядра",
                rich_markdown=True,
            )
            self.input.clear()
            self._refresh_dialog_item_label(dialog_id)
            self.refresh_memory_badge()
            self.status_label.setText(status_txt)
        except sqlite3.Error as exc:
            self.status_label.setText(f"Ошибка записи в диалог: {exc}")
        self.save_session_state()
        return True

    def _submit_cognitive(self, text: str, *, forced_diag: bool = False) -> None:
        from skynet.nlu.self_diag_v2 import is_self_diagnosis_query_v2
        from skynet.nlu.web_grounding_v2 import resolve_contextual_web_query_v2

        cog = self._cognitive_client()
        if cog is None or self.db is None:
            return
        if hasattr(cog, "set_profile_path"):
            cog.set_profile_path(self.profile_path)
        dialog_id = self.dialogs.currentData()
        if not isinstance(dialog_id, int) or dialog_id in self.archive:
            return
        revision = self.input.document().revision()
        lim_turns, lim_chars = self.effective_history_limits()
        history = self._collect_dialog_history(dialog_id, limit_turns=lim_turns, max_chars=lim_chars)
        deep_think = bool(self.btn_deep_think.isChecked())
        web_enabled = bool(self.chk_web_search.isChecked()) and (not forced_diag)

        diag_ctx_dict: dict | None = None
        diag_prompt = ""
        if forced_diag or is_self_diagnosis_query_v2(text):
            diag_ctx_dict = self._collect_self_diag_ctx()
            diag_prompt = str(diag_ctx_dict.get("sanitized_prompt_context") or "")
            web_enabled = False

        # Smart contextual auto-search: triggers on fresh facts, currencies, and follow-up checks («проверишь?», «а в Беларуси?»)
        use_web = False
        web_query = text
        if web_enabled:
            use_web, web_query = resolve_contextual_web_query_v2(text, history)

        mem_prompt = ""
        try:
            mem_prompt = self._memory_store().build_memory_prompt_context(text, top_k=10, max_chars=1000)
        except Exception:
            mem_prompt = ""

        brain_mode = self._chat_brain_mode
        own_seed_id = self._chat_own_seed_id
        if brain_mode == "own_seed":
            use_web = False
        if str(self.desktop.options.get("llm_mode") or "").strip().lower() == "cpu_eco" and brain_mode != "own_seed":
            expected_badge = "Qwen3-1.7B Эко"
        elif brain_mode == "own_seed":
            sp = self._resolve_active_own_seed_spec()
            expected_badge = sp.badge_label if sp is not None else "Skynet-Seed v0.1 · Своя сеть"
        else:
            expected_badge = {
                "moe_35b": "Qwen3.6-35B MoE",
                "cpu_1_7b": "Qwen3-1.7B Эко",
            }.get(brain_mode, "Qwen3-8B")

        self._cog_run_seq += 1
        run_id = self._cog_run_seq
        cancel_ev = threading.Event()
        init_placeholder = (
            "Ищу свежую справку в сети…"
            if use_web
            else ("Глубокий разбор…" if deep_think else "Генерирую ответ…")
        )
        item = self._append_bubble_item(
            None,
            text,
            init_placeholder,
            header_core="Ядро Скайнет",
            model_badge=expected_badge,
            select=True,
            rich_markdown=True,
        )
        bubble = self.messages.itemWidget(item)
        st_obj = {
            "run_id": run_id,
            "profile": self.profile_path,
            "dialog_id": dialog_id,
            "question": text,
            "revision": revision,
            "history_len": len(history),
            "deep_think": deep_think,
            "use_web": use_web,
            "web_domains": [],
            "diag_ctx": diag_ctx_dict,
            "cancel_event": cancel_ev,
            "item": item,
            "bubble": bubble,
            "text_acc": "",
            "think_acc": "",
        }
        self._active_cognitive = st_obj
        self._stream_dirty = False
        self._stream_flush_timer.start()
        self._set_busy(True)
        self.status_label.setText(init_placeholder)
        if self.input.document().revision() == revision:
            self.input.clear()

        shell = getattr(self.desktop, "modern_shell", None)
        if shell is not None and bool(getattr(shell, "_last_gaming_guard_parked", False)):
            gaming_flag: bool | None = True
        elif getattr(self.desktop, "smoke", False):
            gaming_flag = False
        else:
            gaming_flag = None
        smoke_flag = bool(getattr(self.desktop, "smoke", False))
        web_fetcher = getattr(self, "_web_fetcher_fn", None)

        def _worker() -> None:
            web_prompt = ""
            if use_web and not cancel_ev.is_set():
                try:
                    from skynet.nlu.web_grounding_v2 import fetch_web_grounding_v2

                    w_res = fetch_web_grounding_v2(
                        web_query,
                        smoke=smoke_flag,
                        fetcher_fn=web_fetcher,
                    )
                    if w_res.ok and w_res.context_text:
                        web_prompt = w_res.context_text
                        st_obj["web_domains"] = list(w_res.domains)
                except Exception:
                    pass
            try:
                reply = cog.generate_stream(
                    text,
                    mode="chat",
                    history=history,
                    thinking=deep_think,
                    diag_context=diag_prompt,
                    memory_context=mem_prompt,
                    web_context=web_prompt,
                    voice_options=dict(self.desktop.options),
                    brain_override=brain_mode,
                    own_seed_id=own_seed_id,
                    gaming_active=gaming_flag,
                    on_delta=lambda tok: self._cog_bridge.delta.emit(run_id, tok),
                    on_think_delta=lambda tok: self._cog_bridge.think_delta.emit(run_id, tok),
                    cancel_event=cancel_ev,
                )
            except Exception as exc:
                from skynet.nlu.cognitive_core_v2 import CognitiveReply

                reply = CognitiveReply(ok=False, error=f"{type(exc).__name__}: {exc}")
            self._cog_bridge.finished.emit(run_id, reply)

        threading.Thread(target=_worker, name=f"skynet-chat-cog-{run_id}", daemon=True).start()

    def _on_cognitive_delta(self, run_id: int, tok: str) -> None:
        st = self._active_cognitive
        if st is None or st["run_id"] != run_id:
            return
        st["text_acc"] += str(tok or "")
        self._stream_dirty = True

    def _on_cognitive_think_delta(self, run_id: int, tok: str) -> None:
        st = self._active_cognitive
        if st is None or st["run_id"] != run_id:
            return
        st["think_acc"] += str(tok or "")

    def _flush_streaming_bubble(self) -> None:
        st = self._active_cognitive
        if st is None:
            self._stream_flush_timer.stop()
            return
        if not self._stream_dirty:
            return
        self._stream_dirty = False
        bubble = st.get("bubble")
        item = st.get("item")
        txt = st.get("text_acc") or ""
        if bubble is not None and item is not None and txt:
            from skynet.nlu.cognitive_core_v2 import (
                normalize_persona_gender_ru,
                resolve_active_tts_voice_gender_v2,
            )

            eff_g = resolve_active_tts_voice_gender_v2(dict(self.desktop.options))
            try:
                sb = self.messages.verticalScrollBar()
                was_near_bottom = (sb.maximum() - sb.value()) <= 56
                prev_scroll_val = sb.value()
                bubble.set_answer_text(normalize_persona_gender_ru(txt, gender=eff_g))
                self._size_bubble_item(item, bubble)
                if was_near_bottom:
                    self.messages.scrollToBottom()
                    sb.setValue(sb.maximum())
                else:
                    sb.setValue(min(prev_scroll_val, sb.maximum()))
            except RuntimeError:
                pass

    def _on_cognitive_finished(self, run_id: int, reply) -> None:
        st = self._active_cognitive
        if st is None or st["run_id"] != run_id:
            return
        self._active_cognitive = None
        self._stream_flush_timer.stop()
        self._stream_dirty = False

        item = st["item"]
        bubble = st["bubble"]
        dialog_id = st["dialog_id"]
        question = st["question"]
        diag_ctx = st.get("diag_ctx")
        think_txt = str(getattr(reply, "thinking", "") or st.get("think_acc") or "").strip()

        if getattr(reply, "cancelled", False):
            partial = str(getattr(reply, "text", "") or st.get("text_acc") or "").strip()
            row_idx = self.messages.row(item)
            if row_idx >= 0 and not partial:
                self.messages.takeItem(row_idx)
                self._sync_empty_welcome()
            elif bubble is not None and partial:
                try:
                    bubble.set_answer_text(partial + "\n\n[Генерация отменена]")
                    self._size_bubble_item(item, bubble)
                except RuntimeError:
                    pass
            self._preserve_failed_text(question)
            self.status_label.setText("Генерация отменена. Черновик сохранён.")
            self.save_session_state()
            self._set_busy(False)
            return

        if not getattr(reply, "ok", False) or not str(getattr(reply, "text", "") or st.get("text_acc") or "").strip():
            row_idx = self.messages.row(item)
            if row_idx >= 0:
                self.messages.takeItem(row_idx)
                self._sync_empty_welcome()
            raw_err = str(getattr(reply, "error", "") or "").strip()
            if not raw_err or raw_err == "empty_response":
                human_err = "пустой ответ модели (empty_response)"
                raw_err = raw_err or "empty_response"
            else:
                human_err = " ".join(raw_err.splitlines()).strip()
            self._preserve_failed_text(question)
            full_err_msg = f"Ошибка Cognitive Core: {human_err}. Черновик сохранён."
            self.status_label.setText(full_err_msg)
            self.status_label.setToolTip(f"Ошибка Cognitive Core: {raw_err}\nЧерновик вопроса сохранён.")
            self.save_session_state()
            self._set_busy(False)
            return

        from skynet.nlu.cognitive_core_v2 import (
            normalize_persona_gender_ru,
            resolve_active_tts_voice_gender_v2,
            strip_assistant_self_prefix_v2,
        )

        final_raw = re.sub(
            r"<\|/?(?:pad|bos|eos|system|user|intent|assistant|code|calc)\|>",
            "",
            str(getattr(reply, "text", "") or st.get("text_acc") or ""),
        )
        eff_g = resolve_active_tts_voice_gender_v2(dict(self.desktop.options))
        final_text = normalize_persona_gender_ru(
            strip_assistant_self_prefix_v2(final_raw),
            gender=eff_g,
        ).strip()
        pred_intent = str(getattr(reply, "predicted_intent", "") or "").strip()
        web_domains = list(st.get("web_domains") or [])
        badge = str(getattr(reply, "badge_label", "") or getattr(reply, "model_name", "") or "Qwen3-8B")
        backend = str(getattr(reply, "backend", "") or "")
        model_name = str(getattr(reply, "model_name", "") or badge)
        tok_s = float(getattr(reply, "tok_per_sec", 0.0) or 0.0)
        ttft_ms = float(getattr(reply, "ttft_ms", 0.0) or 0.0)
        vram_mib = float(getattr(reply, "vram_mib", 0.0) or 0.0)
        tokens = int(getattr(reply, "tokens", 0) or 0)

        intent_line = f"\nРаспознано намерение (<|intent|>): {pred_intent}" if pred_intent else ""
        interp = (
            f"Модель: {model_name} ({backend}){intent_line}\n"
            f"Скорость: {tok_s:.1f} tok/s · первый токен: {ttft_ms:.0f} мс · токенов: {tokens}\n"
            f"Видеопамять VRAM: {vram_mib:.1f} МБ · режим: {'Глубокий разбор' if st['deep_think'] else 'Стандартный (/no_think)'}"
        )
        canon = f"Вопрос: {question}\nРеплик истории в контексте: {st['history_len']}"
        if isinstance(diag_ctx, dict):
            premises = (
                "Источники самодиагностики Flight Recorder (read-only):\n"
                + "\n".join(diag_ctx.get("sources") or ["(журналы пусты)"])
                + f"\n\n{diag_ctx.get('hw_summary', '')}"
            )
        elif web_domains:
            premises = (
                "Локальный контур Cognitive Core v2 + read-only Свежий поиск (Taint-Shield, 0 прав ОС).\n"
                f"Источники: {', '.join(web_domains)}"
            )
        else:
            premises = "Локальный контур Cognitive Core v2 (ActionAuthority A2: 0 прямых вызовов Windows)."
        proof_val = (
            f"Ход рассуждения (<think>):\n{think_txt}"
            if think_txt
            else json.dumps(
                {
                    "backend": backend,
                    "model": model_name,
                    "tokens": tokens,
                    "ttft_ms": ttft_ms,
                    "tok_per_sec": tok_s,
                    "vram_mib": vram_mib,
                    "web_domains": web_domains,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        passport = {
            "mode": "cognitive_v2",
            "badge_label": badge,
            "predicted_intent": pred_intent,
            "web_domains": web_domains,
            "interpretation": interp,
            "canonical": canon,
            "premises": premises,
            "proof": proof_val,
        }

        sb_fin = self.messages.verticalScrollBar()
        fin_was_near_bottom = (sb_fin.maximum() - sb_fin.value()) <= 56
        fin_prev_scroll = sb_fin.value()
        if bubble is not None:
            try:
                bubble.set_answer_text(final_text, badge, web_domains, pred_intent)
                self._size_bubble_item(item, bubble)
            except RuntimeError:
                pass

        try:
            if self.db is not None and not self._archived() and self.dialogs.currentData() == dialog_id:
                with self.db:
                    row = self.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                        "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            dialog_id,
                            "cognitive-v2",
                            backend,
                            model_name,
                            question,
                            None,
                            "cognitive",
                            final_text,
                            json.dumps(passport, ensure_ascii=False),
                        ),
                    )
                item.setData(Qt.UserRole, row.lastrowid)
                self.messages.setCurrentItem(item)
                self._show_details(item)
                self._refresh_dialog_item_label(dialog_id)
                if fin_was_near_bottom:
                    self.messages.scrollToBottom()
                    sb_fin.setValue(sb_fin.maximum())
                else:
                    sb_fin.setValue(min(fin_prev_scroll, sb_fin.maximum()))
                if backend == "own_seed":
                    done_txt = f"Готово · {tok_s:.0f} tok/s" if tok_s > 0 else "Готово · Своя сеть"
                else:
                    done_txt = f"Готово · {badge} ({tok_s:.0f} tok/s)"
                self.status_label.setText(done_txt)
                self.status_label.setToolTip(done_txt)
        except sqlite3.Error as exc:
            self._preserve_failed_text(question)
            self.status_label.setText(f"Не удалось сохранить ответ в историю: {exc}")
        self.save_session_state()
        self._set_busy(False)

    def submit(self) -> None:
        self.ensure_open()
        if self._is_busy() or not self.dialog.isValid() or self._archived() or self.db is None:
            return
        text = self.input.toPlainText()
        err = validate_message(text)
        if err is not None:
            if err:
                self.status_label.setText(err)
            return

        from skynet.nlu.cognitive_memory_v2 import (
            is_open_memory_screen_command_v2,
            is_open_seed_lab_screen_command_v2,
        )
        from skynet.nlu.speaker_id_v2 import (
            EXPERIMENTAL_SPEAKER_ID_LOCKED,
            SPEAKER_ID_LOCKED_REPLY_RU,
            SpeakerPassportStoreV2,
            parse_speaker_filter_toggle_command_v2,
        )

        if is_open_seed_lab_screen_command_v2(text):
            self.input.clear()
            shell = getattr(self.desktop, "modern_shell", None)
            if shell is not None and hasattr(shell, "open_seed_lab_screen"):
                shell.open_seed_lab_screen()
            self.status_label.setText("Открыта лаборатория «Своя сеть · Skynet-Seed».")
            return

        if is_open_memory_screen_command_v2(text):
            self.input.clear()
            shell = getattr(self.desktop, "modern_shell", None)
            if shell is not None and hasattr(shell, "open_memory_screen"):
                shell.open_memory_screen()
            self.status_label.setText("Открыт раздел «Что я помню».")
            return

        spk_toggle = parse_speaker_filter_toggle_command_v2(text)
        if spk_toggle is not None and not self.desktop.host.closed:
            self.input.clear()
            if EXPERIMENTAL_SPEAKER_ID_LOCKED:
                self.status_label.setText(SPEAKER_ID_LOCKED_REPLY_RU)
                return
            store = SpeakerPassportStoreV2(self.profile_path)
            store.set_enabled(spk_toggle)
            shell = getattr(self.desktop, "modern_shell", None)
            if shell is not None and hasattr(shell, "settings_page"):
                shell.settings_page.sync_speaker_passport_ui()
            state_ru = "включена" if spk_toggle else "отключена (сохранённые профили не затронуты)"
            self.status_label.setText(f"Проверка голоса (Speaker ID) {state_ru}.")
            return

        if self._try_handle_chat_memory_command(text):
            return

        if not self._should_use_proof_core_qprocess():
            self._submit_cognitive(text)
            return

        if self.runtime is None:
            self.status_label.setText(self.runtime_error or "Ресурсы Core недоступны. Текст сохранён.")
            return
        question, reply = (self.pending, text) if self.pending is not None else (text, None)
        self._req_seq += 1
        req_id = self._req_seq
        dialog_id = self.dialogs.currentData()
        revision = self.input.document().revision()
        box = [None]

        def on_started() -> None:
            proc = box[0]
            if self._matches_active(proc, req_id):
                if not feed_core_payload(proc, payload):
                    self._abort(proc, "Не удалось передать запрос Core.", req_id=req_id)

        def on_finished(code, status) -> None:
            self._on_finished(box[0], code, status, req_id=req_id)

        def on_error(error) -> None:
            self._abort(box[0], f"Не удалось запустить процесс Core ({error}).", req_id=req_id)

        def on_timeout() -> None:
            self._abort(box[0], "Превышено время ожидания ответа Core.", req_id=req_id)

        try:
            process, timer, folder, payload, launch = start_core_request(
                self,
                self.runtime,
                question,
                reply,
                on_started=on_started,
                on_finished=on_finished,
                on_error=on_error,
                on_timeout=on_timeout,
            )
        except (OSError, ValueError) as exc:
            self.status_label.setText(f"Ошибка Core: {exc} Черновик сохранён.")
            return
        box[0] = process
        meta = {
            "req_id": req_id,
            "profile": self.profile_path,
            "dialog_id": dialog_id,
            "sent_text": text,
            "timer": timer,
        }
        self.active = (process, folder, question, reply, revision, meta)
        self._set_busy(True)
        self.status_label.setText("Ядро обрабатывает вопрос…")
        try:
            launch()
        except OSError:
            self._abort(process, "Не удалось запустить Core.", req_id=req_id)

    def _on_finished(self, process, code, status, req_id=None) -> None:
        if not self._matches_active(process, req_id):
            return
        _, folder, question, reply, revision, meta = self.active
        self.active = None
        meta["timer"].stop()
        out = bytes(process.readAllStandardOutput())
        err = bytes(process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        try:
            if status != QProcess.NormalExit or code != 0:
                raise ValueError(err or f"Core завершился с кодом {code}.")
            record, state, answer, pending = verify_core_record(out, question, reply)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            self._preserve_failed_text(meta["sent_text"])
            self.status_label.setText(f"Ошибка Core: {exc} Черновик сохранён.")
        else:
            try:
                if self._archived() or self.dialogs.currentData() != meta["dialog_id"]:
                    raise ValueError("read-only archive")
                with self.db:
                    row = self.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,"
                        "reply,state,answer,diagnostic) VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            meta["dialog_id"],
                            CHAT_VERSION,
                            IMPLEMENTATION,
                            SNAPSHOT,
                            question,
                            reply,
                            state,
                            answer,
                            json.dumps(record, ensure_ascii=False),
                        ),
                    )
                self._add_message(row.lastrowid, question, reply, answer, model_badge="Доказательный контур")
                self._refresh_dialog_item_label(meta["dialog_id"])
            except (sqlite3.Error, ValueError) as exc:
                self._preserve_failed_text(meta["sent_text"])
                self.status_label.setText(
                    f"Запись ответа в историю не состоялась ({exc}). Текст сохранён для повтора."
                )
            else:
                self.pending = question if pending else None
                if self.input.document().revision() == revision:
                    self.input.clear()
                self.status_label.setText("Ожидается ответ на уточнение" if self.pending else "Ответ получен")
        self.save_session_state()
        self._set_busy(False)
        folder.cleanup()
        process.deleteLater()

    def _abort(self, process, reason: str, req_id=None) -> None:
        if not self.active or self.active[0] is not process:
            return
        meta = self.active[5]
        if req_id is not None and meta["req_id"] != req_id:
            return
        folder = self.active[1]
        self.active = None
        meta["timer"].stop()
        process.kill()
        process.waitForFinished(2000)
        folder.cleanup()
        process.deleteLater()
        if (
            meta["profile"] == self.profile_path
            and self.dialog.isValid()
            and meta["dialog_id"] == self.dialog.data(Qt.UserRole)
        ):
            self._preserve_failed_text(meta["sent_text"])
        self.save_session_state()
        self._set_busy(False)
        self.status_label.setText(f"Ошибка Core: {reason} Черновик сохранён.")

    def cancel_request(self) -> None:
        if self._active_cognitive is not None:
            ev = self._active_cognitive.get("cancel_event")
            if ev is not None:
                ev.set()
            cog = self._cognitive_client()
            if cog is not None:
                cog.cancel_active()
            self.status_label.setText("Отменяю генерацию…")
            return
        if self.active:
            self.stop_worker()
            self.status_label.setText("Запрос отменён. Черновик сохранён.")
        elif self.pending is not None:
            self.pending = None
            self.save_session_state()
            self.status_label.setText("Уточнение сброшено.")
        self._set_busy(False)

    def stop_worker(self) -> None:
        if self._active_cognitive is not None:
            st = self._active_cognitive
            self._active_cognitive = None
            self._stream_flush_timer.stop()
            ev = st.get("cancel_event")
            if ev is not None:
                ev.set()
            cog = self._cognitive_client()
            if cog is not None:
                cog.cancel_active()
        if self.active:
            self._abort(self.active[0], "Запрос отменён.")

    def shutdown(self) -> None:
        if not self._initialized and self.db is None and not self._is_busy():
            return
        self.stop_worker()
        self.save_session_state()
        self._dismiss_dialog_undo_bar()
        if self.db is not None:
            try:
                self.db.close()
            except Exception:
                pass
            self.db = None
        self._initialized = False
        self.dialog = QPersistentModelIndex()
        self.pending = None
        self.unsent_texts = ()
        self.input.clear()
        self._refresh_unsent_bar()


def format_steps_ru(count: int) -> str:
    """Return grammatically correct Russian step count: '1 шаг' / '2–4 шага' / '5 шагов'."""
    n = abs(int(count))
    mod100 = n % 100
    mod10 = n % 10
    if 11 <= mod100 <= 14:
        word = "шагов"
    elif mod10 == 1:
        word = "шаг"
    elif 2 <= mod10 <= 4:
        word = "шага"
    else:
        word = "шагов"
    return f"{int(count)} {word}"


class LearningPage(QWidget):
    """Real personal phrases, long-term memory («Что я помню»), Skynet-Seed Lab & Growth Diary, scenarios, and export."""

    decision_proposed = Signal(str, dict)
    state_refreshed = Signal()
    scenario_run_requested = Signal(str, list)
    open_seed_in_chat_requested = Signal(str)

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._queue_items: list = []
        self._scenarios: list = []
        self._last_erased_fact: dict | None = None
        self._last_deleted_memory_fact = None
        self._last_deleted_seed_checkpoint: dict | None = None
        self._memory_card_widgets: list[QWidget] = []
        self._seed_diary_widgets: list[QWidget] = []
        self._seed_ckpt_row_widgets: list[QWidget] = []
        self._seed_curriculum_cache_rows: list[dict] = []
        self._arena_exam_cursor: int = 0
        self._seed_exam_last_report: dict | None = None
        self._seed_trainer = None
        self._seed_training_busy: bool = False
        self._seed_bg_loop_active: bool = False
        self._seed_bridge = _SeedTrainerBridge(self)
        self._seed_bridge.progress.connect(self._on_seed_train_progress)
        self._seed_bridge.exam_progress.connect(self._on_seed_exam_progress)
        self._seed_bridge.finished.connect(self._on_seed_job_finished)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(scroll)
        self._body = body
        body.setMinimumWidth(0)
        body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Обучение и память", body)
        title.setObjectName("PageTitle")
        title.setMinimumWidth(0)
        title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.page_title_label = title
        self.context_combo = _WheelSafeComboBox(body)
        self.context_combo.addItem("Дома", "home")
        self.context_combo.addItem("На работе", "work")
        self.context_combo.currentIndexChanged.connect(self._on_context_changed)
        head.addWidget(title, 1)
        head.addWidget(QLabel("Контекст:", body))
        head.addWidget(self.context_combo)
        root.addLayout(head)

        banner = QLabel(
            "Личные фразы, короткие имена, долговременная память и собственная нейросеть Skynet-Seed работают локально в вашем профиле.",
            body,
        )
        banner.setObjectName("MutedNote")
        banner.setWordWrap(True)
        banner.setMinimumWidth(0)
        banner.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.banner_label = banner
        root.addWidget(banner)

        # Top 6-pill navigation bar STRICTLY ABOVE all cards (zero orphan cards above the menu!)
        self.top_tabs_host = QWidget(body)
        self.top_tabs_host.setObjectName("LearningTopTabsBar")
        self.top_tabs_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.top_tabs_host.setStyleSheet("QWidget#LearningTopTabsBar { background: transparent; border: none; }")
        seg_row = _CompactFlowLayout(self.top_tabs_host, h_spacing=6, v_spacing=6)
        self._section_filter = "all"
        self.filter_buttons: dict[str, QPushButton] = {}
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        for f_key, f_label in (
            ("all", "Все"),
            ("seed", "Своя сеть · Skynet-Seed"),
            ("memory", "Что я помню (0)"),
            ("scenarios", "Сценарии-макросы"),
            ("phrases", "Личные фразы и имена"),
            ("queue", "Очередь и экспорт"),
        ):
            pill = QPushButton(f_label, self.top_tabs_host)
            pill.setObjectName("SegmentPill")
            pill.setCheckable(True)
            pill.setChecked(f_key == "all")
            pill.setCursor(Qt.PointingHandCursor)
            pill.clicked.connect(lambda _c=False, k=f_key: self.set_section_filter(k))
            self._filter_group.addButton(pill)
            self.filter_buttons[f_key] = pill
            seg_row.addWidget(pill)
        root.addWidget(self.top_tabs_host)

        # Own Neural Network Laboratory & Growth Diary («Своя сеть · Skynet-Seed v0.3», 0 modal dialogs!)
        seed_card, sdl = _card(body, spacing=8)
        self._seed_card = seed_card
        seed_hdr = QHBoxLayout()
        seed_hdr.setSpacing(8)
        self.seed_card_cap = QLabel("СОБСТВЕННАЯ НЕЙРОСЕТЬ · ЛАБОРАТОРИЯ SKYNET-SEED V0.3", seed_card)
        self.seed_card_cap.setObjectName("SectionCap")
        self.seed_card_cap.setWordWrap(True)
        self.seed_card_cap.setMinimumWidth(0)
        self.seed_status_pill = QLabel("Ожидает рождения", seed_card)
        self.seed_status_pill.setObjectName("ChatModelBadge")
        self.seed_status_pill.setTextFormat(Qt.PlainText)
        seed_hdr.addWidget(self.seed_card_cap, 1)
        seed_hdr.addWidget(self.seed_status_pill, 0)
        sdl.addLayout(seed_hdr)

        self.seed_subtitle_label = QLabel(
            "Собственный русский UTF-8 BPE-словарь (16384, совместим с 12288/8192/4096), трансформер RoPE-GQA-SwiGLU (~44.84M) с двухфазным обучением "
            "Pre-training + SFT, цепочкой мысли <|think|>, физикой вместимости, мульти-маской отрицаний, Щитом Уверенности и Val-Loss Auto-Stop.",
            seed_card,
        )
        self.seed_subtitle_label.setObjectName("MutedNote")
        self.seed_subtitle_label.setWordWrap(True)
        self.seed_subtitle_label.setMinimumWidth(0)
        sdl.addWidget(self.seed_subtitle_label)

        self.seed_metrics_frame = QFrame(seed_card)
        self.seed_metrics_frame.setObjectName("SeedMetricsCard")
        self.seed_metrics_frame.setStyleSheet(
            "QFrame#SeedMetricsCard { background-color: rgba(11, 22, 34, 185); "
            "border: 1px solid rgba(90, 210, 192, 55); border-radius: 10px; }"
        )
        sml = QVBoxLayout(self.seed_metrics_frame)
        sml.setContentsMargins(10, 8, 10, 8)
        sml.setSpacing(4)
        self.seed_arch_label = QLabel("Архитектура: Skynet-Seed v0.3 · RoPE-GQA-SwiGLU (BPE 16384)", self.seed_metrics_frame)
        self.seed_arch_label.setTextFormat(Qt.PlainText)
        self.seed_arch_label.setWordWrap(True)
        self.seed_arch_label.setStyleSheet("color:#eaf4f2;font-size:12px;font-weight:600;border:none;background:transparent;")
        self.seed_progress_label = QLabel("Шагов: 0 · Прочитано токенов: 0 · Уроков: 0", self.seed_metrics_frame)
        self.seed_progress_label.setTextFormat(Qt.PlainText)
        self.seed_progress_label.setWordWrap(True)
        self.seed_progress_label.setStyleSheet("color:#c7ebe4;font-size:12px;border:none;background:transparent;")
        self.seed_loss_label = QLabel("Loss учебника: — · Проверочный Val Loss: — (зерно ещё не создано)", self.seed_metrics_frame)
        self.seed_loss_label.setTextFormat(Qt.PlainText)
        self.seed_loss_label.setWordWrap(True)
        self.seed_loss_label.setStyleSheet("color:#7ff5e3;font-size:12px;font-weight:700;border:none;background:transparent;")
        self.seed_hw_label = QLabel("GPU: — °C · VRAM: 0.0 МБ", self.seed_metrics_frame)
        self.seed_hw_label.setTextFormat(Qt.PlainText)
        self.seed_hw_label.setWordWrap(True)
        self.seed_hw_label.setStyleSheet("color:#9ab8b3;font-size:11.5px;border:none;background:transparent;")
        self.seed_loss_bar = QProgressBar(self.seed_metrics_frame)
        self.seed_loss_bar.setRange(0, 100)
        self.seed_loss_bar.setValue(0)
        self.seed_loss_bar.setTextVisible(False)
        self.seed_loss_bar.setFixedHeight(7)
        self.seed_loss_bar.setStyleSheet(
            "QProgressBar { background-color: rgba(20, 38, 54, 190); border: none; border-radius: 3px; }"
            "QProgressBar::chunk { background-color: #28c4ab; border-radius: 3px; }"
        )
        sml.addWidget(self.seed_arch_label)
        sml.addWidget(self.seed_progress_label)
        sml.addWidget(self.seed_loss_label)
        sml.addWidget(self.seed_loss_bar)
        sml.addWidget(self.seed_hw_label)
        sdl.addWidget(self.seed_metrics_frame)

        from skynet.nlu.skynet_seed_curriculum_v2 import TEACHER_TOPIC_SPECS

        seed_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_seed_primary = QPushButton("Создать зерно с нуля", seed_card)
        self.btn_seed_primary.setObjectName("PrimaryBtn")
        self.btn_seed_primary.setCursor(Qt.PointingHandCursor)
        self.btn_seed_bg = QPushButton("Фоновое обучение", seed_card)
        self.btn_seed_bg.setCursor(Qt.PointingHandCursor)
        self.btn_seed_pause = QPushButton("Пауза", seed_card)
        self.btn_seed_pause.setEnabled(False)
        self.btn_seed_pause.setCursor(Qt.PointingHandCursor)
        self.seed_teacher_topic_combo = _WheelSafeComboBox(seed_card)
        self.seed_teacher_topic_combo.setMinimumWidth(148)
        self.seed_teacher_topic_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.seed_teacher_topic_combo.setToolTip("Тема новых уроков при генерации от локального Учителя (35B / 8B)")
        for t_key, t_lbl, _t_tags, _t_desc in TEACHER_TOPIC_SPECS:
            self.seed_teacher_topic_combo.addItem(t_lbl, t_key)
        self.btn_seed_teacher = QPushButton("+ Уроки от Учителя (35B)", seed_card)
        self.btn_seed_teacher.setCursor(Qt.PointingHandCursor)
        self.btn_seed_checkpoint = QPushButton("Зафиксировать чекпоинт", seed_card)
        self.btn_seed_checkpoint.setCursor(Qt.PointingHandCursor)
        self.btn_seed_open_chat = QPushButton("Открыть в Диалоге с Ядром →", seed_card)
        self.btn_seed_open_chat.setCursor(Qt.PointingHandCursor)
        self.btn_seed_clear_teacher = QPushButton("Очистить уроки Учителя", seed_card)
        self.btn_seed_clear_teacher.setCursor(Qt.PointingHandCursor)
        self.btn_seed_clear_teacher.hide()
        self.btn_seed_reinit = QPushButton("Новое зерно с нуля", seed_card)
        self.btn_seed_reinit.setCursor(Qt.PointingHandCursor)
        self.btn_seed_reinit.hide()
        for sb_w in (
            self.btn_seed_primary,
            self.btn_seed_bg,
            self.btn_seed_pause,
            self.seed_teacher_topic_combo,
            self.btn_seed_teacher,
            self.btn_seed_checkpoint,
            self.btn_seed_open_chat,
            self.btn_seed_clear_teacher,
            self.btn_seed_reinit,
        ):
            seed_btns.addWidget(sb_w)
        sdl.addLayout(seed_btns)

        # Researcher inline tools row (Live .md Guide, Curriculum Viewer, Open Nursery Folder, Checkpoint Arena A vs B)
        seed_tools_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_seed_guide = QPushButton("? Инструкция по обучению", seed_card)
        self.btn_seed_guide.setObjectName("QuickChip")
        self.btn_seed_guide.setCheckable(True)
        self.btn_seed_guide.setCursor(Qt.PointingHandCursor)
        self.btn_seed_curriculum_viewer = QPushButton("Просмотр учебника", seed_card)
        self.btn_seed_curriculum_viewer.setObjectName("QuickChip")
        self.btn_seed_curriculum_viewer.setCheckable(True)
        self.btn_seed_curriculum_viewer.setCursor(Qt.PointingHandCursor)
        self.btn_seed_open_dir = QPushButton("Открыть папку датасетов", seed_card)
        self.btn_seed_open_dir.setObjectName("QuickChip")
        self.btn_seed_open_dir.setCursor(Qt.PointingHandCursor)
        self.btn_seed_arena_toggle = QPushButton("Сравнить чекпоинты (А vs Б)", seed_card)
        self.btn_seed_arena_toggle.setObjectName("QuickChip")
        self.btn_seed_arena_toggle.setCheckable(True)
        self.btn_seed_arena_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_seed_exam_toggle = QPushButton("Экзамен зрелости (25×5)", seed_card)
        self.btn_seed_exam_toggle.setObjectName("QuickChip")
        self.btn_seed_exam_toggle.setCheckable(True)
        self.btn_seed_exam_toggle.setCursor(Qt.PointingHandCursor)
        for st_btn in (
            self.btn_seed_guide,
            self.btn_seed_curriculum_viewer,
            self.btn_seed_open_dir,
            self.btn_seed_arena_toggle,
            self.btn_seed_exam_toggle,
        ):
            seed_tools_row.addWidget(st_btn)
        sdl.addLayout(seed_tools_row)

        self.seed_note_label = QLabel("", seed_card)
        self.seed_note_label.setTextFormat(Qt.PlainText)
        self.seed_note_label.setWordWrap(True)
        self.seed_note_label.setMinimumWidth(0)
        self.seed_note_label.setStyleSheet("color:#8df5e5;font-size:12px;border:none;background:transparent;")
        self.seed_note_label.hide()
        sdl.addWidget(self.seed_note_label)

        # 1) Inline Dark-Glass Live `.md` Guide Panel (`seed-lab-guide.md`, 0 modal windows!)
        self.seed_guide_panel = QFrame(seed_card)
        self.seed_guide_panel.setObjectName("SeedGuidePanel")
        self.seed_guide_panel.setStyleSheet(
            "QFrame#SeedGuidePanel { background-color: rgba(8, 17, 27, 215); "
            "border: 1px solid rgba(74, 224, 202, 85); border-radius: 10px; }"
        )
        sgp_lay = QVBoxLayout(self.seed_guide_panel)
        sgp_lay.setContentsMargins(10, 8, 10, 8)
        sgp_lay.setSpacing(4)
        self.seed_guide_scroll = QScrollArea(self.seed_guide_panel)
        self.seed_guide_scroll.setWidgetResizable(True)
        self.seed_guide_scroll.setFrameShape(QFrame.NoFrame)
        self.seed_guide_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.seed_guide_scroll.setMinimumHeight(175)
        self.seed_guide_scroll.setMaximumHeight(255)
        self.seed_guide_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        guide_inner = QWidget(self.seed_guide_scroll)
        guide_inner.setObjectName("SeedGuideInner")
        guide_inner.setStyleSheet("QWidget#SeedGuideInner { background: transparent; border: none; }")
        gi_lay = QVBoxLayout(guide_inner)
        gi_lay.setContentsMargins(2, 2, 6, 2)
        self.seed_guide_html_label = QLabel("", guide_inner)
        self.seed_guide_html_label.setTextFormat(Qt.RichText)
        self.seed_guide_html_label.setWordWrap(True)
        self.seed_guide_html_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.seed_guide_html_label.setStyleSheet("background: transparent; border: none;")
        gi_lay.addWidget(self.seed_guide_html_label)
        gi_lay.addStretch(1)
        self.seed_guide_scroll.setWidget(guide_inner)
        sgp_lay.addWidget(self.seed_guide_scroll)
        self.seed_guide_panel.hide()
        sdl.addWidget(self.seed_guide_panel)

        # 2) Inline Curriculum Viewer Panel (`curriculum_cache.jsonl` + `teacher_lessons.jsonl`)
        self.seed_curriculum_panel = QFrame(seed_card)
        self.seed_curriculum_panel.setObjectName("SeedCurriculumPanel")
        self.seed_curriculum_panel.setStyleSheet(
            "QFrame#SeedCurriculumPanel { background-color: rgba(8, 17, 27, 210); "
            "border: 1px solid rgba(90, 210, 192, 65); border-radius: 10px; }"
        )
        scp_lay = QVBoxLayout(self.seed_curriculum_panel)
        scp_lay.setContentsMargins(10, 8, 10, 8)
        scp_lay.setSpacing(6)
        scp_top = QHBoxLayout()
        scp_top.setSpacing(8)
        self.seed_curriculum_filter_input = QLineEdit(self.seed_curriculum_panel)
        self.seed_curriculum_filter_input.setMinimumWidth(0)
        self.seed_curriculum_filter_input.setClearButtonEnabled(True)
        self.seed_curriculum_filter_input.setPlaceholderText(
            "Фильтр учебника (слово, питон, счёт, облако, намерение, учитель)…"
        )
        self.seed_curriculum_count_label = QLabel("Примеров: 0", self.seed_curriculum_panel)
        self.seed_curriculum_count_label.setObjectName("MutedNote")
        self.seed_curriculum_count_label.setTextFormat(Qt.PlainText)
        scp_top.addWidget(self.seed_curriculum_filter_input, 1)
        scp_top.addWidget(self.seed_curriculum_count_label, 0)
        self.seed_curriculum_view = QPlainTextEdit(self.seed_curriculum_panel)
        self.seed_curriculum_view.setReadOnly(True)
        self.seed_curriculum_view.setMinimumHeight(140)
        self.seed_curriculum_view.setMaximumHeight(195)
        self.seed_curriculum_view.setStyleSheet(
            "QPlainTextEdit { font-family: Consolas, 'Cascadia Mono', monospace; font-size: 11px; "
            "background: #0a141e; color: #d3ece8; border: 1px solid #1c3540; border-radius: 7px; padding: 6px; }"
        )
        scp_lay.addLayout(scp_top)
        scp_lay.addWidget(self.seed_curriculum_view)
        self.seed_curriculum_panel.hide()
        sdl.addWidget(self.seed_curriculum_panel)

        # 3) Inline Checkpoint Arena (`А vs Б` + Unseen Exam Bank, 0 modal windows!)
        self.seed_arena_panel = QFrame(seed_card)
        self.seed_arena_panel.setObjectName("SeedArenaPanel")
        self.seed_arena_panel.setStyleSheet(
            "QFrame#SeedArenaPanel { background-color: rgba(9, 19, 30, 215); "
            "border: 1px solid rgba(82, 222, 200, 78); border-radius: 10px; }"
        )
        sap_lay = QVBoxLayout(self.seed_arena_panel)
        sap_lay.setContentsMargins(10, 8, 10, 8)
        sap_lay.setSpacing(6)
        sap_cap = QLabel("АРЕНА СРАВНЕНИЯ ЧЕКПОИНТОВ (А VS Б) · НЕЗАУЧЕННЫЙ ЭКЗАМЕН", self.seed_arena_panel)
        sap_cap.setObjectName("SectionCap")
        sap_lay.addWidget(sap_cap)

        arena_sel_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        lbl_a = QLabel("Снимок А:", self.seed_arena_panel)
        lbl_a.setObjectName("MutedNote")
        self.arena_combo_a = _WheelSafeComboBox(self.seed_arena_panel)
        self.arena_combo_a.setMinimumWidth(190)
        self.arena_combo_a.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        lbl_b = QLabel("Снимок Б:", self.seed_arena_panel)
        lbl_b.setObjectName("MutedNote")
        self.arena_combo_b = _WheelSafeComboBox(self.seed_arena_panel)
        self.arena_combo_b.setMinimumWidth(190)
        self.arena_combo_b.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        arena_sel_row.addWidget(lbl_a)
        arena_sel_row.addWidget(self.arena_combo_a)
        arena_sel_row.addWidget(lbl_b)
        arena_sel_row.addWidget(self.arena_combo_b)
        sap_lay.addLayout(arena_sel_row)

        arena_q_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.arena_question_input = QLineEdit(self.seed_arena_panel)
        self.arena_question_input.setMinimumWidth(240)
        self.arena_question_input.setClearButtonEnabled(True)
        self.arena_question_input.setPlaceholderText("Вопрос для экзамена двух снимков (напр. вне учебника)…")
        self.btn_arena_random_q = QPushButton("Случайный вопрос вне учебника", self.seed_arena_panel)
        self.btn_arena_random_q.setCursor(Qt.PointingHandCursor)
        self.btn_arena_run = QPushButton("Сравнить ответы", self.seed_arena_panel)
        self.btn_arena_run.setObjectName("PrimaryBtn")
        self.btn_arena_run.setCursor(Qt.PointingHandCursor)
        arena_q_row.addWidget(self.arena_question_input)
        arena_q_row.addWidget(self.btn_arena_random_q)
        arena_q_row.addWidget(self.btn_arena_run)
        sap_lay.addLayout(arena_q_row)

        arena_cols = QHBoxLayout()
        arena_cols.setSpacing(8)
        self.arena_col_a = QFrame(self.seed_arena_panel)
        self.arena_col_a.setObjectName("SeedArenaColA")
        self.arena_col_a.setMinimumWidth(0)
        self.arena_col_a.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.arena_col_a.setStyleSheet(
            "QFrame#SeedArenaColA { background-color: rgba(13, 25, 38, 200); "
            "border: 1px solid rgba(116, 186, 178, 52); border-radius: 8px; }"
        )
        ca_lay = QVBoxLayout(self.arena_col_a)
        ca_lay.setContentsMargins(9, 7, 9, 7)
        ca_lay.setSpacing(4)
        self.arena_title_a = QLabel("Снимок А", self.arena_col_a)
        self.arena_title_a.setTextFormat(Qt.PlainText)
        self.arena_title_a.setWordWrap(True)
        self.arena_title_a.setMinimumWidth(0)
        self.arena_title_a.setStyleSheet("color:#ffd27a;font-size:11.5px;font-weight:700;border:none;background:transparent;")
        self.arena_meta_a = QLabel("Намерение: — · Скорость: —", self.arena_col_a)
        self.arena_meta_a.setTextFormat(Qt.PlainText)
        self.arena_meta_a.setWordWrap(True)
        self.arena_meta_a.setMinimumWidth(0)
        self.arena_meta_a.setStyleSheet("color:#9ab8b3;font-size:11px;border:none;background:transparent;")
        self.arena_ans_a = QLabel("Нажмите «Случайный вопрос вне учебника» и «Сравнить ответы».", self.arena_col_a)
        self.arena_ans_a.setTextFormat(Qt.PlainText)
        self.arena_ans_a.setWordWrap(True)
        self.arena_ans_a.setMinimumWidth(0)
        self.arena_ans_a.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.arena_ans_a.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.arena_ans_a.setStyleSheet("color:#eaf4f2;font-size:12px;border:none;background:transparent;")
        ca_lay.addWidget(self.arena_title_a)
        ca_lay.addWidget(self.arena_meta_a)
        ca_lay.addWidget(self.arena_ans_a, 1)

        self.arena_col_b = QFrame(self.seed_arena_panel)
        self.arena_col_b.setObjectName("SeedArenaColB")
        self.arena_col_b.setMinimumWidth(0)
        self.arena_col_b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.arena_col_b.setStyleSheet(
            "QFrame#SeedArenaColB { background-color: rgba(12, 28, 38, 210); "
            "border: 1px solid rgba(74, 224, 202, 78); border-radius: 8px; }"
        )
        cb_lay = QVBoxLayout(self.arena_col_b)
        cb_lay.setContentsMargins(9, 7, 9, 7)
        cb_lay.setSpacing(4)
        self.arena_title_b = QLabel("Снимок Б", self.arena_col_b)
        self.arena_title_b.setTextFormat(Qt.PlainText)
        self.arena_title_b.setWordWrap(True)
        self.arena_title_b.setMinimumWidth(0)
        self.arena_title_b.setStyleSheet("color:#7ff5e3;font-size:11.5px;font-weight:700;border:none;background:transparent;")
        self.arena_meta_b = QLabel("Намерение: — · Скорость: —", self.arena_col_b)
        self.arena_meta_b.setTextFormat(Qt.PlainText)
        self.arena_meta_b.setWordWrap(True)
        self.arena_meta_b.setMinimumWidth(0)
        self.arena_meta_b.setStyleSheet("color:#9ef7e8;font-size:11px;border:none;background:transparent;")
        self.arena_ans_b = QLabel("Ответ второго снимка появится здесь бок о бок.", self.arena_col_b)
        self.arena_ans_b.setTextFormat(Qt.PlainText)
        self.arena_ans_b.setWordWrap(True)
        self.arena_ans_b.setMinimumWidth(0)
        self.arena_ans_b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.arena_ans_b.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.arena_ans_b.setStyleSheet("color:#eaf8f5;font-size:12px;font-weight:600;border:none;background:transparent;")
        cb_lay.addWidget(self.arena_title_b)
        cb_lay.addWidget(self.arena_meta_b)
        cb_lay.addWidget(self.arena_ans_b, 1)

        arena_cols.addWidget(self.arena_col_a, 1)
        arena_cols.addWidget(self.arena_col_b, 1)
        sap_lay.addLayout(arena_cols)
        self.seed_arena_panel.hide()
        sdl.addWidget(self.seed_arena_panel)

        # 3b) Inline Cognitive Maturity Exam (`25 вопросов · 50 баллов`, `.md` & `.csv` Timeline, 0 modal windows!)
        self.seed_exam_panel = QFrame(seed_card)
        self.seed_exam_panel.setObjectName("SeedExamPanel")
        self.seed_exam_panel.setStyleSheet(
            "QFrame#SeedExamPanel { background-color: rgba(8, 18, 29, 218); "
            "border: 1px solid rgba(74, 224, 202, 86); border-radius: 10px; }"
        )
        sep_lay = QVBoxLayout(self.seed_exam_panel)
        sep_lay.setContentsMargins(10, 8, 10, 8)
        sep_lay.setSpacing(6)
        sep_cap = QLabel(
            "ЭКЗАМЕН КОГНИТИВНОЙ ЗРЕЛОСТИ (25 ВОПРОСОВ · 50 БАЛЛОВ · ЛЕПЕТ → СПЕЦИАЛИСТ)",
            self.seed_exam_panel,
        )
        sep_cap.setObjectName("SectionCap")
        sep_cap.setWordWrap(True)
        sep_cap.setMinimumWidth(0)
        sep_lay.addWidget(sep_cap)

        exam_top_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        lbl_suite = QLabel("Набор:", self.seed_exam_panel)
        lbl_suite.setObjectName("MutedNote")
        self.exam_suite_combo = _WheelSafeComboBox(self.seed_exam_panel)
        self.exam_suite_combo.setMinimumWidth(215)
        self.exam_suite_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.exam_suite_combo.addItem("Золотой стандарт (25 вопросов · 5 уровней)", "golden")
        self.exam_suite_combo.addItem("Мой секретный экзамен", "custom")

        lbl_exam_tgt = QLabel("Снимок:", self.seed_exam_panel)
        lbl_exam_tgt.setObjectName("MutedNote")
        self.exam_target_combo = _WheelSafeComboBox(self.seed_exam_panel)
        self.exam_target_combo.setMinimumWidth(195)
        self.exam_target_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)

        self.btn_exam_run = QPushButton("Прогнать экзамен (50 баллов)", self.seed_exam_panel)
        self.btn_exam_run.setObjectName("PrimaryBtn")
        self.btn_exam_run.setCursor(Qt.PointingHandCursor)

        self.btn_exam_open_timeline = QPushButton("Открыть таблицу хроники", self.seed_exam_panel)
        self.btn_exam_open_timeline.setCursor(Qt.PointingHandCursor)

        for ex_w in (
            lbl_suite,
            self.exam_suite_combo,
            lbl_exam_tgt,
            self.exam_target_combo,
            self.btn_exam_run,
            self.btn_exam_open_timeline,
        ):
            exam_top_row.addWidget(ex_w)
        sep_lay.addLayout(exam_top_row)

        self.exam_custom_box = QWidget(self.seed_exam_panel)
        self.exam_custom_box.setObjectName("ExamCustomBox")
        self.exam_custom_box.setStyleSheet("QWidget#ExamCustomBox { background: transparent; border: none; }")
        ecb_lay = QVBoxLayout(self.exam_custom_box)
        ecb_lay.setContentsMargins(0, 2, 0, 2)
        ecb_lay.setSpacing(5)
        ecb_hint = QLabel(
            "По одному вопросу на строку (сохраняется локально в runtime-профиле custom_blind_exam.json вне Git):",
            self.exam_custom_box,
        )
        ecb_hint.setObjectName("MutedNote")
        ecb_hint.setWordWrap(True)
        self.exam_custom_edit = QPlainTextEdit(self.exam_custom_box)
        self.exam_custom_edit.setMinimumHeight(92)
        self.exam_custom_edit.setMaximumHeight(138)
        self.exam_custom_edit.setPlaceholderText("Введите свои секретные вопросы (по одному вопросу на строку)…")
        self.exam_custom_edit.setStyleSheet(
            "QPlainTextEdit { font-family: 'Segoe UI', sans-serif; font-size: 11.5px; "
            "background: #0a141e; color: #e2f5f1; border: 1px solid #1c3540; border-radius: 7px; padding: 6px; }"
        )
        ecb_btn_row = QHBoxLayout()
        ecb_btn_row.setContentsMargins(0, 0, 0, 0)
        self.btn_exam_save_custom = QPushButton("Сохранить мой список", self.exam_custom_box)
        self.btn_exam_save_custom.setObjectName("QuickChip")
        self.btn_exam_save_custom.setCursor(Qt.PointingHandCursor)
        ecb_btn_row.addWidget(self.btn_exam_save_custom, 0)
        ecb_btn_row.addStretch(1)
        ecb_lay.addWidget(ecb_hint)
        ecb_lay.addWidget(self.exam_custom_edit)
        ecb_lay.addLayout(ecb_btn_row)
        self.exam_custom_box.hide()
        sep_lay.addWidget(self.exam_custom_box)

        self.exam_summary_label = QLabel(
            "Шкала зрелости: 0–10 «Лепет» · 11–20 «Попугай» · 21–32 «Школьник» · 33–42 «Студент» · 43–50 «Специалист».",
            self.seed_exam_panel,
        )
        self.exam_summary_label.setTextFormat(Qt.PlainText)
        self.exam_summary_label.setWordWrap(True)
        self.exam_summary_label.setMinimumWidth(0)
        self.exam_summary_label.setStyleSheet(
            "color:#7ff5e3;font-size:12px;font-weight:700;border:none;background:transparent;"
        )
        sep_lay.addWidget(self.exam_summary_label)

        self.exam_results_view = QPlainTextEdit(self.seed_exam_panel)
        self.exam_results_view.setReadOnly(True)
        self.exam_results_view.setMinimumHeight(155)
        self.exam_results_view.setMaximumHeight(235)
        self.exam_results_view.setPlaceholderText(
            "Нажмите «Прогнать экзамен (50 баллов)» — ответы, баллы 0–2 по всем 25 вопросам и стадия зрелости появятся здесь и запишутся в cognitive_exam_timeline.md / .csv."
        )
        self.exam_results_view.setStyleSheet(
            "QPlainTextEdit { font-family: Consolas, 'Cascadia Mono', monospace; font-size: 11px; "
            "background: #09131d; color: #d9f2ed; border: 1px solid #1c3540; border-radius: 7px; padding: 6px; }"
        )
        sep_lay.addWidget(self.exam_results_view)
        self.seed_exam_panel.hide()
        sdl.addWidget(self.seed_exam_panel)

        # 4) Saved Checkpoints Manager (`0` modal dialogs, Pin `★` + 10 s non-blocking Undo bar)
        self.seed_checkpoints_cap = QLabel("СОХРАНЁННЫЕ ЧЕКПОИНТЫ ПИТОМНИКА", seed_card)
        self.seed_checkpoints_cap.setObjectName("SectionCap")
        self.seed_checkpoints_cap.setWordWrap(True)
        self.seed_checkpoints_cap.setMinimumWidth(0)
        self.seed_checkpoints_cap.hide()
        sdl.addWidget(self.seed_checkpoints_cap)

        self.seed_ckpt_undo_bar = QFrame(seed_card)
        self.seed_ckpt_undo_bar.setObjectName("ChatUndoBar")
        scu_lay = QHBoxLayout(self.seed_ckpt_undo_bar)
        scu_lay.setContentsMargins(10, 6, 10, 6)
        scu_lay.setSpacing(8)
        self.seed_ckpt_undo_label = QLabel("Чекпоинт удалён.", self.seed_ckpt_undo_bar)
        self.seed_ckpt_undo_label.setTextFormat(Qt.PlainText)
        self.seed_ckpt_undo_label.setWordWrap(True)
        self.seed_ckpt_undo_label.setStyleSheet("color:#c7f7ee;font-size:12px;border:none;background:transparent;")
        self.btn_restore_seed_ckpt = QPushButton("Восстановить", self.seed_ckpt_undo_bar)
        self.btn_restore_seed_ckpt.setObjectName("PrimaryBtn")
        self.btn_restore_seed_ckpt.setIconSize(QSize(13, 13))
        self.btn_restore_seed_ckpt.setIcon(make_icon("undo", 13, "#041614"))
        self.btn_restore_seed_ckpt.setCursor(Qt.PointingHandCursor)
        self.btn_dismiss_seed_ckpt_undo = QPushButton("", self.seed_ckpt_undo_bar)
        self.btn_dismiss_seed_ckpt_undo.setObjectName("ChatUndoCloseBtn")
        self.btn_dismiss_seed_ckpt_undo.setIconSize(QSize(12, 12))
        self.btn_dismiss_seed_ckpt_undo.setIcon(make_icon("close", 12, "#9debe0"))
        self.btn_dismiss_seed_ckpt_undo.setFixedSize(26, 26)
        self.btn_dismiss_seed_ckpt_undo.setToolTip("Скрыть уведомление")
        self.btn_dismiss_seed_ckpt_undo.setCursor(Qt.PointingHandCursor)
        scu_lay.addWidget(self.seed_ckpt_undo_label, 1)
        scu_lay.addWidget(self.btn_restore_seed_ckpt, 0)
        scu_lay.addWidget(self.btn_dismiss_seed_ckpt_undo, 0)
        self.seed_ckpt_undo_bar.hide()
        sdl.addWidget(self.seed_ckpt_undo_bar)

        self._seed_ckpt_undo_timer = QTimer(self)
        self._seed_ckpt_undo_timer.setSingleShot(True)
        self._seed_ckpt_undo_timer.setInterval(10_000)
        self._seed_ckpt_undo_timer.timeout.connect(self._dismiss_seed_ckpt_undo_bar)

        self.seed_checkpoints_host = QWidget(seed_card)
        self.seed_checkpoints_host.setObjectName("SeedCheckpointsHost")
        self.seed_checkpoints_host.setStyleSheet("QWidget#SeedCheckpointsHost { background: transparent; }")
        self.seed_checkpoints_layout = QVBoxLayout(self.seed_checkpoints_host)
        self.seed_checkpoints_layout.setContentsMargins(0, 2, 0, 2)
        self.seed_checkpoints_layout.setSpacing(5)
        self.seed_checkpoints_host.hide()
        sdl.addWidget(self.seed_checkpoints_host)

        self.seed_diary_cap = QLabel("ДНЕВНИК ВЗРОСЛЕНИЯ (ДО И ПОСЛЕ · ЭТАЛОННЫЕ ВОПРОСЫ)", seed_card)
        self.seed_diary_cap.setObjectName("SectionCap")
        self.seed_diary_cap.setWordWrap(True)
        self.seed_diary_cap.setMinimumWidth(0)
        sdl.addWidget(self.seed_diary_cap)

        self.seed_diary_host = QWidget(seed_card)
        self.seed_diary_host.setObjectName("SeedDiaryHost")
        self.seed_diary_host.setStyleSheet("QWidget#SeedDiaryHost { background: transparent; }")
        self.seed_diary_layout = QVBoxLayout(self.seed_diary_host)
        self.seed_diary_layout.setContentsMargins(0, 2, 0, 2)
        self.seed_diary_layout.setSpacing(6)
        sdl.addWidget(self.seed_diary_host)
        root.addWidget(seed_card)

        self.btn_seed_primary.clicked.connect(self._on_seed_primary_clicked)
        self.btn_seed_reinit.clicked.connect(self.create_seed_from_scratch)
        self.btn_seed_bg.clicked.connect(self.start_seed_background_training)
        self.btn_seed_pause.clicked.connect(self.pause_seed_training)
        self.btn_seed_teacher.clicked.connect(self.request_seed_teacher_lessons)
        self.btn_seed_clear_teacher.clicked.connect(self.clear_seed_teacher_lessons)
        self.btn_seed_checkpoint.clicked.connect(self.freeze_seed_checkpoint)
        self.btn_seed_open_chat.clicked.connect(self.open_seed_in_core_chat)
        self.btn_seed_guide.toggled.connect(self.toggle_seed_guide_panel)
        self.btn_seed_curriculum_viewer.toggled.connect(self.toggle_seed_curriculum_panel)
        self.seed_curriculum_filter_input.textChanged.connect(lambda _t: self._refresh_seed_curriculum_preview())
        self.btn_seed_open_dir.clicked.connect(self.open_seed_datasets_folder)
        self.btn_seed_arena_toggle.toggled.connect(self.toggle_seed_arena_panel)
        self.arena_question_input.returnPressed.connect(self.run_seed_checkpoint_arena)
        self.btn_arena_random_q.clicked.connect(self.pick_random_unseen_arena_question)
        self.btn_arena_run.clicked.connect(self.run_seed_checkpoint_arena)
        self.btn_seed_exam_toggle.toggled.connect(self.toggle_seed_exam_panel)
        for _chk_chip in (
            self.btn_seed_guide,
            self.btn_seed_curriculum_viewer,
            self.btn_seed_arena_toggle,
            self.btn_seed_exam_toggle,
        ):
            _chk_chip.toggled.connect(lambda _c, b=_chk_chip: b.updateGeometry())
        self.exam_suite_combo.currentIndexChanged.connect(self._on_exam_suite_changed)
        self.btn_exam_save_custom.clicked.connect(self.save_custom_blind_seed_exam)
        self.btn_exam_run.clicked.connect(self.run_seed_maturity_exam)
        self.btn_exam_open_timeline.clicked.connect(self.open_seed_exam_timeline)
        self.btn_restore_seed_ckpt.clicked.connect(self.restore_deleted_seed_checkpoint)
        self.btn_dismiss_seed_ckpt_undo.clicked.connect(self._dismiss_seed_ckpt_undo_bar)

        # Unified home for Long-Term Core Memory («Что я помню») directly inside LearningPage (zero redirects!)
        mem_card, mcl = _card(body, spacing=8)
        self._memory_card = mem_card
        self.memory_card_cap = QLabel("ДОЛГОВРЕМЕННАЯ ПАМЯТЬ ЯДРА · ЧТО Я ПОМНЮ (0)", mem_card)
        self.memory_card_cap.setObjectName("SectionCap")
        self.memory_card_cap.setWordWrap(True)
        self.memory_card_cap.setMinimumWidth(0)
        mcl.addWidget(self.memory_card_cap)

        self.memory_subtitle_label = QLabel(
            "Только факты с вашего согласия (голосом, в чате или вручную). Секреты отклоняются.",
            mem_card,
        )
        self.memory_subtitle_label.setObjectName("MutedNote")
        self.memory_subtitle_label.setWordWrap(True)
        self.memory_subtitle_label.setMinimumWidth(0)
        mcl.addWidget(self.memory_subtitle_label)

        mem_add_row = QHBoxLayout()
        mem_add_row.setSpacing(6)
        self.memory_add_input = QLineEdit(mem_card)
        self.memory_add_input.setMinimumWidth(0)
        self.memory_add_input.setMaxLength(280)
        self.memory_add_input.setPlaceholderText("+ Добавить факт… (до 280 символов)")
        self.memory_add_input.setClearButtonEnabled(True)
        self.memory_add_input.returnPressed.connect(self.add_manual_memory_fact)
        self.btn_memory_add = QPushButton("Запомнить", mem_card)
        self.btn_memory_add.setObjectName("PrimaryBtn")
        self.btn_memory_add.setIconSize(QSize(13, 13))
        self.btn_memory_add.setIcon(make_icon("plus", 13, "#041614"))
        self.btn_memory_add.setCursor(Qt.PointingHandCursor)
        self.btn_memory_add.clicked.connect(self.add_manual_memory_fact)
        mem_add_row.addWidget(self.memory_add_input, 1)
        mem_add_row.addWidget(self.btn_memory_add, 0)
        mcl.addLayout(mem_add_row)

        self.memory_search_input = QLineEdit(mem_card)
        self.memory_search_input.setObjectName("ChatSidebarSearch")
        self.memory_search_input.setMinimumWidth(0)
        self.memory_search_input.setPlaceholderText("Фильтр по сохранённым фактам…")
        self.memory_search_input.setClearButtonEnabled(True)
        self.memory_search_input.textChanged.connect(lambda _t: self.refresh_memory_view())
        mcl.addWidget(self.memory_search_input)

        self.memory_status_label = QLabel("", mem_card)
        self.memory_status_label.setTextFormat(Qt.PlainText)
        self.memory_status_label.setWordWrap(True)
        self.memory_status_label.setMinimumWidth(0)
        self.memory_status_label.setStyleSheet("color:#ffd27a;font-size:11.5px;border:none;background:transparent;")
        self.memory_status_label.hide()
        mcl.addWidget(self.memory_status_label)

        self.memory_undo_bar = QFrame(mem_card)
        self.memory_undo_bar.setObjectName("ChatUndoBar")
        mu_lay = QHBoxLayout(self.memory_undo_bar)
        mu_lay.setContentsMargins(10, 6, 10, 6)
        mu_lay.setSpacing(8)
        self.memory_undo_label = QLabel("Факт удалён.", self.memory_undo_bar)
        self.memory_undo_label.setTextFormat(Qt.PlainText)
        self.memory_undo_label.setWordWrap(True)
        self.memory_undo_label.setStyleSheet("color:#c7f7ee;font-size:12px;border:none;background:transparent;")
        self.btn_restore_memory_fact = QPushButton("Восстановить", self.memory_undo_bar)
        self.btn_restore_memory_fact.setObjectName("PrimaryBtn")
        self.btn_restore_memory_fact.setIconSize(QSize(13, 13))
        self.btn_restore_memory_fact.setIcon(make_icon("undo", 13, "#041614"))
        self.btn_restore_memory_fact.setCursor(Qt.PointingHandCursor)
        self.btn_restore_memory_fact.clicked.connect(self.restore_deleted_memory_fact)
        self.btn_dismiss_memory_undo = QPushButton("", self.memory_undo_bar)
        self.btn_dismiss_memory_undo.setObjectName("ChatUndoCloseBtn")
        self.btn_dismiss_memory_undo.setIconSize(QSize(12, 12))
        self.btn_dismiss_memory_undo.setIcon(make_icon("close", 12, "#9debe0"))
        self.btn_dismiss_memory_undo.setFixedSize(26, 26)
        self.btn_dismiss_memory_undo.setToolTip("Скрыть уведомление")
        self.btn_dismiss_memory_undo.setCursor(Qt.PointingHandCursor)
        self.btn_dismiss_memory_undo.clicked.connect(self._dismiss_memory_undo_bar)
        mu_lay.addWidget(self.memory_undo_label, 1)
        mu_lay.addWidget(self.btn_restore_memory_fact, 0)
        mu_lay.addWidget(self.btn_dismiss_memory_undo, 0)
        self.memory_undo_bar.hide()
        mcl.addWidget(self.memory_undo_bar)

        self._memory_undo_timer = QTimer(self)
        self._memory_undo_timer.setSingleShot(True)
        self._memory_undo_timer.setInterval(10_000)
        self._memory_undo_timer.timeout.connect(self._dismiss_memory_undo_bar)

        self.memory_cards_host = QWidget(mem_card)
        self.memory_cards_host.setObjectName("MemoryCardsHost")
        self.memory_cards_host.setStyleSheet("QWidget#MemoryCardsHost { background: transparent; }")
        self.memory_cards_layout = QVBoxLayout(self.memory_cards_host)
        self.memory_cards_layout.setContentsMargins(0, 2, 0, 2)
        self.memory_cards_layout.setSpacing(6)
        mcl.addWidget(self.memory_cards_host)
        root.addWidget(mem_card)

        # Short names card
        alias_card, al = _card(body, spacing=8)
        self._alias_card = alias_card
        al_cap = QLabel("КОРОТКИЕ ИМЕНА (ПРИЛОЖЕНИЯ И ДЛИТЕЛЬНОСТИ)", alias_card)
        al_cap.setObjectName("SectionCap")
        al_cap.setWordWrap(True)
        al_cap.setMinimumWidth(0)
        al.addWidget(al_cap)
        al_row = QHBoxLayout()
        al_row.setSpacing(8)
        self.kind_combo = _WheelSafeComboBox(alias_card)
        self.kind_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.kind_combo.setMinimumContentsLength(12)
        self.kind_combo.setMinimumWidth(156)
        self.kind_combo.addItem("Приложение", "alias")
        self.kind_combo.addItem("Длительность", "duration")
        self.short_name = QLineEdit(alias_card)
        self.short_name.setMinimumWidth(0)
        self.short_name.setPlaceholderText("Короткое имя (напр. «заметки» или «чай»)")
        self.app_combo = _WheelSafeComboBox(alias_card)
        self.app_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.app_combo.setMinimumContentsLength(10)
        self.app_combo.setMinimumWidth(132)
        for label_txt, code in APPS.items():
            self.app_combo.addItem(label_txt.capitalize(), code)
        self.short_secs = _WheelSafeSpinBox(alias_card)
        self.short_secs.setRange(1, 86400)
        self.short_secs.setSuffix(" с")
        self.short_secs.setValue(180)
        self._short_secs_wrap, self.btn_short_secs_minus, self.btn_short_secs_plus = _build_spin_stepper(
            self.short_secs, alias_card
        )
        self.val_stack = QStackedWidget(alias_card)
        self.val_stack.addWidget(self.app_combo)
        self.val_stack.addWidget(self._short_secs_wrap)
        self.val_stack.setMaximumHeight(36)
        self.kind_combo.currentIndexChanged.connect(self.val_stack.setCurrentIndex)
        self.btn_add_short = QPushButton("Запомнить", alias_card)
        self.btn_add_short.setObjectName("PrimaryBtn")
        al_row.addWidget(self.kind_combo)
        al_row.addWidget(self.short_name, 1)
        al_row.addWidget(self.val_stack)
        al_row.addWidget(self.btn_add_short)
        al.addLayout(al_row)
        root.addWidget(alias_card)

        # Personal phrases card
        ph_card, pl = _card(body, spacing=8)
        self._ph_card = ph_card
        pl_cap = QLabel("ЛИЧНЫЕ ФРАЗЫ (2–16 РУССКИХ СЛОВ)", ph_card)
        pl_cap.setObjectName("SectionCap")
        pl_cap.setWordWrap(True)
        pl_cap.setMinimumWidth(0)
        pl.addWidget(pl_cap)
        self.phrase_input = QLineEdit(ph_card)
        self.phrase_input.setMinimumWidth(0)
        self.phrase_input.setMaxLength(120)
        self.phrase_input.setPlaceholderText("Например: «пора заваривать чай»")
        self.meaning_combo = _WheelSafeComboBox(ph_card)
        self.meaning_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.meaning_combo.setMinimumContentsLength(12)
        self.meaning_combo.setMinimumWidth(0)
        self.meaning_combo.addItem("Выберите смысл", None)
        for key, label_txt in PHRASE_READS.items():
            self.meaning_combo.addItem(label_txt, key)
        self.meaning_combo.addItem("Запустить таймер", "SET_TIMER")
        for key, label_txt in PHRASE_ACTIONS.items():
            self.meaning_combo.addItem(label_txt, key)
        self.phrase_duration = _WheelSafeSpinBox(ph_card)
        self.phrase_duration.setRange(1, 86400)
        self.phrase_duration.setSuffix(" с")
        self.phrase_duration.setValue(180)
        self._phrase_duration_wrap, self.btn_phrase_dur_minus, self.btn_phrase_dur_plus = _build_spin_stepper(
            self.phrase_duration, ph_card
        )
        self._phrase_duration_wrap.hide()
        self.phrase_duration.hide()

        def _sync_phrase_dur_visible() -> None:
            is_timer = self.meaning_combo.currentData() == "SET_TIMER"
            self._phrase_duration_wrap.setVisible(is_timer)
            self.phrase_duration.setVisible(is_timer)

        self.meaning_combo.currentIndexChanged.connect(_sync_phrase_dur_visible)
        self.btn_bind_phrase = QPushButton("Привязать", ph_card)
        self.btn_bind_phrase.setObjectName("PrimaryBtn")
        p_row = QHBoxLayout()
        p_row.setSpacing(8)
        p_row.addWidget(self.phrase_input, 2)
        p_row.addWidget(self.meaning_combo, 1)
        p_row.addWidget(self._phrase_duration_wrap)
        p_row.addWidget(self.btn_bind_phrase)
        pl.addLayout(p_row)
        note_row = QHBoxLayout()
        note_row.setSpacing(8)
        self.note_label = QLabel("", ph_card)
        self.note_label.setTextFormat(Qt.PlainText)
        self.note_label.setWordWrap(True)
        self.note_label.setMinimumWidth(0)
        self.note_label.setStyleSheet("color:#8df5e5;font-size:12px;")
        self.btn_restore_fact = QPushButton("Восстановить", ph_card)
        self.btn_restore_fact.setObjectName("PrimaryBtn")
        self.btn_restore_fact.setIconSize(QSize(13, 13))
        self.btn_restore_fact.setIcon(make_icon("undo", 13, "#041614"))
        self.btn_restore_fact.hide()
        self.btn_restore_fact.clicked.connect(self.restore_last_erased)
        note_row.addWidget(self.note_label, 1)
        note_row.addWidget(self.btn_restore_fact)
        pl.addLayout(note_row)
        root.addWidget(ph_card)

        # Examples queue card
        q_card, ql = _card(body, spacing=8)
        self._q_card = q_card
        ql_cap = QLabel("ОЧЕРЕДЬ ПРИМЕРОВ ПРИВЕТСТВИЙ (НЕАКТИВНЫ ДО ПОДТВЕРЖДЕНИЯ)", q_card)
        ql_cap.setObjectName("SectionCap")
        ql_cap.setWordWrap(True)
        ql_cap.setMinimumWidth(0)
        ql.addWidget(ql_cap)
        self.queue_list = QListWidget(q_card)
        self.queue_list.setMaximumHeight(100)
        ql.addWidget(self.queue_list)
        q_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_use_example = QPushButton("В личные фразы", q_card)
        self.btn_withdraw_example = QPushButton("Удалить из очереди", q_card)
        self.btn_use_example.setEnabled(False)
        self.btn_withdraw_example.setEnabled(False)
        q_btns.addWidget(self.btn_use_example)
        q_btns.addWidget(self.btn_withdraw_example)
        ql.addLayout(q_btns)
        root.addWidget(q_card)

        # Saved bindings card
        f_card, fl = _card(body, spacing=8)
        self._f_card = f_card
        fl_cap = QLabel("СОХРАНЁННЫЕ ПРИВЯЗКИ", f_card)
        fl_cap.setObjectName("SectionCap")
        fl_cap.setWordWrap(True)
        fl_cap.setMinimumWidth(0)
        fl.addWidget(fl_cap)
        self.facts_list = QListWidget(f_card)
        self.facts_list.setMinimumHeight(110)
        fl.addWidget(self.facts_list)
        f_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_erase = QPushButton("Отозвать и удалить", f_card)
        self.btn_erase.setObjectName("DangerBtn")
        self.btn_save_copy = QPushButton("Сохранить копию", f_card)
        self.btn_restore_copy = QPushButton("Восстановить копию", f_card)
        f_btns.addWidget(self.btn_erase)
        f_btns.addWidget(self.btn_save_copy)
        f_btns.addWidget(self.btn_restore_copy)
        fl.addLayout(f_btns)
        root.addWidget(f_card)

        # Personal voice scenarios card (macros 2-10 steps, UI 3.0, zero modal dialogs)
        sc_card, scl = _card(body, spacing=8)
        self._sc_card = sc_card
        sc_cap = QLabel("ЛИЧНЫЕ ГОЛОСОВЫЕ СЦЕНАРИИ (МАКРОСЫ 2–10 ШАГОВ)", sc_card)
        sc_cap.setObjectName("SectionCap")
        sc_cap.setWordWrap(True)
        sc_cap.setMinimumWidth(0)
        scl.addWidget(sc_cap)
        sc_hint = QLabel(
            "Сценарии хранятся в вашем профиле и сохраняются при обновлениях. "
            "Каждый шаг проверяется перед запуском; важные системные действия всегда требуют подтверждения.",
            sc_card,
        )
        sc_hint.setObjectName("MutedNote")
        sc_hint.setWordWrap(True)
        sc_hint.setMinimumWidth(0)
        scl.addWidget(sc_hint)

        sc_top = QHBoxLayout()
        sc_top.setSpacing(8)
        self.scenario_trigger_input = QLineEdit(sc_card)
        self.scenario_trigger_input.setMinimumWidth(0)
        self.scenario_trigger_input.setMaxLength(96)
        self.scenario_trigger_input.setPlaceholderText("Фраза-триггер (напр. «режим игры» или «доброе утро»)")
        self.scenario_context_combo = _WheelSafeComboBox(sc_card)
        self.scenario_context_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.scenario_context_combo.setMinimumContentsLength(8)
        self.scenario_context_combo.setMinimumWidth(0)
        self.scenario_context_combo.addItem("Везде", "any")
        self.scenario_context_combo.addItem("Дома", "home")
        self.scenario_context_combo.addItem("На работе", "work")
        self.btn_save_scenario = QPushButton("Сохранить сценарий", sc_card)
        self.btn_save_scenario.setObjectName("PrimaryBtn")
        sc_top.addWidget(self.scenario_trigger_input, 2)
        sc_top.addWidget(self.scenario_context_combo)
        sc_top.addWidget(self.btn_save_scenario)
        scl.addLayout(sc_top)

        self.scenario_steps_input = QPlainTextEdit(sc_card)
        self.scenario_steps_input.setMaximumHeight(82)
        self.scenario_steps_input.setPlaceholderText(
            "2–10 шагов через «;», перенос строки или «затем» "
            "(напр.: открой докер; открой вебшторм; открой эклипс; включи туннель)"
        )
        scl.addWidget(self.scenario_steps_input)

        self.scenario_note_label = QLabel("", sc_card)
        self.scenario_note_label.setTextFormat(Qt.PlainText)
        self.scenario_note_label.setWordWrap(True)
        self.scenario_note_label.setMinimumWidth(0)
        self.scenario_note_label.setStyleSheet("color:#8df5e5;font-size:12px;")
        scl.addWidget(self.scenario_note_label)

        self.scenarios_list = QListWidget(sc_card)
        self.scenarios_list.setMinimumHeight(90)
        self.scenarios_list.setMaximumHeight(150)
        scl.addWidget(self.scenarios_list)

        sc_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_run_scenario = QPushButton("Запустить", sc_card)
        self.btn_run_scenario.setObjectName("PrimaryBtn")
        self.btn_toggle_scenario = QPushButton("Вкл/Выкл", sc_card)
        self.btn_delete_scenario = QPushButton("Удалить", sc_card)
        self.btn_delete_scenario.setObjectName("DangerBtn")
        self.btn_run_scenario.setEnabled(False)
        self.btn_toggle_scenario.setEnabled(False)
        self.btn_delete_scenario.setEnabled(False)
        sc_btns.addWidget(self.btn_run_scenario)
        sc_btns.addWidget(self.btn_toggle_scenario)
        sc_btns.addWidget(self.btn_delete_scenario)
        scl.addLayout(sc_btns)
        root.addWidget(sc_card)

        # Approved lessons export bridge card (.exe -> JSON)
        ex_card, exl = _card(body, spacing=8)
        self._ex_card = ex_card
        ex_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ex_cap = QLabel("МОСТ ЭКСПОРТА ОДОБРЕННЫХ УРОКОВ В JSON (ДЛЯ ДООБУЧЕНИЯ NLU V2)", ex_card)
        ex_cap.setObjectName("SectionCap")
        ex_cap.setWordWrap(True)
        ex_cap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ex_cap.setMinimumWidth(0)
        exl.addWidget(ex_cap)
        self.export_summary_label = QLabel(
            "Одобрено привязок: 0 · Отозвано: 0 · Личных сценариев: 0", ex_card
        )
        self.export_summary_label.setTextFormat(Qt.PlainText)
        self.export_summary_label.setWordWrap(True)
        self.export_summary_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.export_summary_label.setMinimumWidth(0)
        self.export_summary_label.setStyleSheet("color:#d6f5ef;font-size:12.5px;font-weight:600;")
        exl.addWidget(self.export_summary_label)
        ex_hint = QLabel(
            "Отзыв любой привязки кнопкой «Отозвать и удалить» сразу исключает её из экспорта "
            "и фиксирует отмену. Личные пути, имя пользователя, история чата, напоминания, журналы и "
            "неразобранная очередь примеров не экспортируются.",
            ex_card,
        )
        ex_hint.setObjectName("MutedNote")
        ex_hint.setWordWrap(True)
        ex_hint.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ex_hint.setMinimumWidth(0)
        self.export_hint_label = ex_hint
        exl.addWidget(ex_hint)
        ex_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_export_lessons = QPushButton("Экспортировать одобренные уроки в JSON", ex_card)
        self.btn_export_lessons.setObjectName("PrimaryBtn")
        self.btn_open_exports_dir = QPushButton("Открыть папку экспорта", ex_card)
        ex_btns.addWidget(self.btn_export_lessons)
        ex_btns.addWidget(self.btn_open_exports_dir)
        exl.addLayout(ex_btns)
        self.export_status_label = QLabel("", ex_card)
        self.export_status_label.setTextFormat(Qt.PlainText)
        self.export_status_label.setWordWrap(True)
        self.export_status_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.export_status_label.setMinimumWidth(0)
        self.export_status_label.setStyleSheet("color:#8df5e5;font-size:12px;")
        exl.addWidget(self.export_status_label)
        root.addWidget(ex_card)
        for _card_w in (
            self._seed_card,
            self._memory_card,
            self._alias_card,
            self._ph_card,
            self._q_card,
            self._f_card,
            self._sc_card,
            self._ex_card,
        ):
            _card_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        root.addStretch(1)

        self.btn_add_short.clicked.connect(self.submit_short_binding)
        self.btn_bind_phrase.clicked.connect(self.submit_phrase_binding)
        self.queue_list.itemSelectionChanged.connect(self._sync_queue_buttons)
        self.btn_use_example.clicked.connect(lambda: self._review_queue_item(withdraw=False))
        self.btn_withdraw_example.clicked.connect(lambda: self._review_queue_item(withdraw=True))
        self.btn_erase.clicked.connect(self.erase_selected)
        self.btn_save_copy.clicked.connect(lambda: self._memory_admin("save"))
        self.btn_restore_copy.clicked.connect(lambda: self._memory_admin("restore"))
        self.btn_save_scenario.clicked.connect(self.save_personal_scenario)
        self.scenarios_list.itemSelectionChanged.connect(self._sync_scenario_buttons)
        self.btn_run_scenario.clicked.connect(self.run_selected_scenario)
        self.btn_toggle_scenario.clicked.connect(self.toggle_selected_scenario)
        self.btn_delete_scenario.clicked.connect(self.delete_selected_scenario)
        self.btn_export_lessons.clicked.connect(self.export_approved_lessons)
        self.btn_open_exports_dir.clicked.connect(self.open_exports_folder)
        self.refresh_memory_card()
        self.refresh_seed_lab_view()
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def _memory_store(self):
        from skynet.nlu.cognitive_memory_v2 import CognitiveMemoryStoreV2

        return CognitiveMemoryStoreV2(self.desktop.host.profile.path)

    def _dismiss_memory_undo_bar(self) -> None:
        self._memory_undo_timer.stop()
        self._last_deleted_memory_fact = None
        self.memory_undo_bar.hide()

    def show_memory_undo_banner(self, removed_fact) -> None:
        if removed_fact is None:
            return
        self._last_deleted_memory_fact = removed_fact
        self.memory_undo_label.setText("Факт удалён.")
        self.memory_undo_bar.show()
        self._memory_undo_timer.start(10_000)

    def _set_memory_status(self, message: str, *, is_error: bool = False) -> None:
        msg = str(message or "").strip()
        if not msg:
            self.memory_status_label.clear()
            self.memory_status_label.hide()
            return
        color = "#ffd27a" if is_error else "#9debe0"
        self.memory_status_label.setStyleSheet(
            f"color:{color};font-size:11.5px;border:none;background:transparent;"
        )
        self.memory_status_label.setText(msg)
        self.memory_status_label.show()

    def add_manual_memory_fact(self) -> bool:
        if self.desktop.host.closed:
            return False
        raw = self.memory_add_input.text().strip()
        if not raw:
            self._set_memory_status("Введите текст факта, который нужно запомнить.", is_error=True)
            return False
        try:
            fact, err = self._memory_store().add_fact(raw, source="manual", origin_quote=raw)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._set_memory_status(f"Не удалось сохранить факт: {exc}", is_error=True)
            return False
        if fact is None:
            self._set_memory_status(err or "Факт отклонён.", is_error=True)
            return False
        self.memory_add_input.clear()
        self._set_memory_status(f"Запомнила: {fact.fact_text}", is_error=False)
        self.refresh_memory_view()
        return True

    def delete_memory_fact_by_id(self, fact_id: int) -> bool:
        if self.desktop.host.closed:
            return False
        try:
            removed = self._memory_store().delete_fact(int(fact_id))
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._set_memory_status(f"Не удалось удалить факт: {exc}", is_error=True)
            return False
        if removed is None:
            return False
        self.show_memory_undo_banner(removed)
        self._set_memory_status("")
        self.refresh_memory_view()
        return True

    def restore_deleted_memory_fact(self) -> bool:
        snap = self._last_deleted_memory_fact
        if snap is None or self.desktop.host.closed:
            self._dismiss_memory_undo_bar()
            return False
        try:
            restored, err = self._memory_store().restore_fact(snap)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._set_memory_status(f"Не удалось восстановить факт: {exc}", is_error=True)
            return False
        if restored is None:
            self._set_memory_status(err or "Не удалось восстановить факт.", is_error=True)
            return False
        self._dismiss_memory_undo_bar()
        self._set_memory_status("Факт восстановлен.", is_error=False)
        self.refresh_memory_view()
        return True

    def _build_memory_fact_card(self, fact) -> QFrame:
        from skynet.nlu.cognitive_memory_v2 import SOURCE_LABELS_RU, format_fact_date_local_ru

        card = QFrame(self.memory_cards_host)
        card.setObjectName("MemoryFactCard")
        card.setProperty("factId", int(fact.id))
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        src_badge = QLabel(SOURCE_LABELS_RU.get(fact.source, fact.source), card)
        src_badge.setObjectName("MemorySourceBadge")
        src_badge.setProperty("memSource", fact.source)
        src_badge.setTextFormat(Qt.PlainText)

        date_lbl = QLabel(format_fact_date_local_ru(fact.updated_utc), card)
        date_lbl.setObjectName("MutedNote")
        date_lbl.setTextFormat(Qt.PlainText)

        btn_edit = QPushButton("", card)
        btn_edit.setObjectName("HeaderIconBtn")
        btn_edit.setIconSize(QSize(13, 13))
        btn_edit.setIcon(make_icon("edit", 13, "#c9e7e2"))
        btn_edit.setFixedSize(28, 26)
        btn_edit.setToolTip("Редактировать факт")
        btn_edit.setAccessibleName("Редактировать факт")
        btn_edit.setCursor(Qt.PointingHandCursor)

        btn_del = QPushButton("", card)
        btn_del.setObjectName("DangerBtn")
        btn_del.setProperty("iconOnly", True)
        btn_del.setIconSize(QSize(13, 13))
        btn_del.setIcon(make_icon("trash", 13, "#ffc5cc"))
        btn_del.setFixedSize(28, 26)
        btn_del.setToolTip("Удалить факт")
        btn_del.setAccessibleName("Удалить факт")
        btn_del.setCursor(Qt.PointingHandCursor)

        top.addWidget(src_badge, 0)
        top.addWidget(date_lbl, 0)
        top.addStretch(1)
        top.addWidget(btn_edit, 0)
        top.addWidget(btn_del, 0)
        cl.addLayout(top)

        lbl_text = QLabel(fact.fact_text, card)
        lbl_text.setTextFormat(Qt.PlainText)
        lbl_text.setWordWrap(True)
        lbl_text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        lbl_text.setStyleSheet("color:#eaf4f2;font-size:12.5px;border:none;background:transparent;")
        cl.addWidget(lbl_text)

        # Inline 1-click editor row (ZERO modal dialogs, high-contrast emerald Save button at 100% & 125% DPI)
        edit_box = QWidget(card)
        edit_box.setObjectName("MemoryEditBox")
        edit_box.setStyleSheet("QWidget#MemoryEditBox { background: transparent; border: none; }")
        el = QHBoxLayout(edit_box)
        el.setContentsMargins(0, 2, 0, 0)
        el.setSpacing(6)
        edit_input = QLineEdit(fact.fact_text, edit_box)
        edit_input.setMaxLength(280)
        btn_save = QPushButton("Сохранить", edit_box)
        btn_save.setObjectName("PrimaryBtn")
        btn_save.setStyleSheet(
            "QPushButton#PrimaryBtn { background-color: #28c4ab; color: #041411; "
            "border: 1px solid #45ebd0; border-radius: 8px; padding: 6px 14px; font-weight: 700; }"
            "QPushButton#PrimaryBtn:hover:!disabled { background-color: #3ad4ba; color: #041411; }"
        )
        btn_save.setCursor(Qt.PointingHandCursor)
        btn_cancel = QPushButton("Отмена", edit_box)
        btn_cancel.setStyleSheet(
            "QPushButton { background-color: #162636; color: #eaf4f2; "
            "border: 1px solid rgba(142, 204, 196, 95); border-radius: 8px; padding: 6px 12px; }"
            "QPushButton:hover:!disabled { background-color: #20364c; border-color: rgba(142, 224, 212, 145); }"
        )
        btn_cancel.setCursor(Qt.PointingHandCursor)
        el.addWidget(edit_input, 1)
        el.addWidget(btn_save, 0)
        el.addWidget(btn_cancel, 0)
        edit_box.hide()
        cl.addWidget(edit_box)

        def _enter_edit(_checked=False) -> None:
            edit_input.setText(lbl_text.text())
            lbl_text.hide()
            edit_box.show()
            edit_input.setFocus()
            edit_input.selectAll()

        def _cancel_edit(_checked=False) -> None:
            edit_box.hide()
            lbl_text.show()

        def _save_edit(_checked=False, fid=int(fact.id)) -> None:
            new_val = edit_input.text().strip()
            try:
                upd, err = self._memory_store().update_fact(fid, new_val)
            except (OSError, ValueError, sqlite3.Error) as exc:
                self._set_memory_status(f"Ошибка сохранения: {exc}", is_error=True)
                return
            if upd is None:
                self._set_memory_status(err or "Не удалось обновить факт.", is_error=True)
                return
            self._set_memory_status("Факт обновлён.", is_error=False)
            self.refresh_memory_view()

        btn_edit.clicked.connect(_enter_edit)
        btn_cancel.clicked.connect(_cancel_edit)
        btn_save.clicked.connect(_save_edit)
        edit_input.returnPressed.connect(_save_edit)
        btn_del.clicked.connect(lambda _c=False, fid=int(fact.id): self.delete_memory_fact_by_id(fid))

        card.lbl_text = lbl_text  # type: ignore[attr-defined]
        card.src_badge = src_badge  # type: ignore[attr-defined]
        card.btn_edit = btn_edit  # type: ignore[attr-defined]
        card.btn_delete = btn_del  # type: ignore[attr-defined]
        card.edit_box = edit_box  # type: ignore[attr-defined]
        card.edit_input = edit_input  # type: ignore[attr-defined]
        card.btn_save = btn_save  # type: ignore[attr-defined]
        card.btn_cancel = btn_cancel  # type: ignore[attr-defined]
        install_ru_context_menu_tree(card)
        return card

    def refresh_memory_view(self) -> int:
        if self.desktop.host.closed:
            return 0
        query = self.memory_search_input.text().strip() if hasattr(self, "memory_search_input") else ""
        try:
            store = self._memory_store()
            total_cnt = store.count_facts()
            facts = store.list_facts(query=query)
        except Exception:
            total_cnt = 0
            facts = []
        self.memory_card_cap.setText(f"ДОЛГОВРЕМЕННАЯ ПАМЯТЬ ЯДРА · ЧТО Я ПОМНЮ ({total_cnt})")
        mem_pill = self.filter_buttons.get("memory")
        if mem_pill is not None:
            mem_pill.setText(f"Что я помню ({total_cnt})")

        while self.memory_cards_layout.count() > 0:
            item = self.memory_cards_layout.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._memory_card_widgets.clear()

        if not facts:
            empty = QLabel(
                "По вашему фильтру ничего не найдено."
                if query
                else "В долговременной памяти пока нет фактов. Добавьте запись выше или скажите: «Скайнет, запомни…».",
                self.memory_cards_host,
            )
            empty.setObjectName("MutedNote")
            empty.setWordWrap(True)
            self.memory_cards_layout.addWidget(empty)
            self._memory_card_widgets.append(empty)
            return total_cnt

        for fact in facts:
            card = self._build_memory_fact_card(fact)
            self.memory_cards_layout.addWidget(card)
            self._memory_card_widgets.append(card)
        return total_cnt

    def refresh_memory_card(self) -> int:
        return self.refresh_memory_view()

    def focus_memory_card(self) -> None:
        """Switch to the dedicated «Что я помню (N)» top tab inside LearningPage and scroll to the top."""
        self.refresh_memory_view()
        if self._section_filter != "memory":
            self.set_section_filter("memory")
        sb = self.scroll.verticalScrollBar()
        if sb is not None:
            sb.setValue(0)

    def focus_seed_lab_card(self) -> None:
        """Switch to the dedicated «Своя сеть · Skynet-Seed» top tab inside LearningPage and scroll to the top."""
        self.refresh_seed_lab_view()
        if self._section_filter != "seed":
            self.set_section_filter("seed")
        sb = self.scroll.verticalScrollBar()
        if sb is not None:
            sb.setValue(0)

    def _get_seed_trainer(self):
        if self.desktop.host.closed:
            return None
        prof = Path(self.desktop.host.profile.path).resolve()
        if self._seed_trainer is None or self._seed_trainer.profile_path.resolve() != prof:
            if self._seed_trainer is not None:
                try:
                    self._seed_trainer.close()
                except Exception:
                    pass
            from skynet.nlu.skynet_seed_v2 import SkynetSeedTrainerClientV1

            self._seed_trainer = SkynetSeedTrainerClientV1(
                prof,
                assets_root=getattr(self.desktop.port.assets, "root", None),
                idle_exit_sec=180.0,
            )
        return self._seed_trainer

    def _set_seed_note(self, message: str, *, is_error: bool = False) -> None:
        msg = str(message or "").strip()
        if not msg:
            self.seed_note_label.clear()
            self.seed_note_label.hide()
            return
        color = "#ffd27a" if is_error else "#8df5e5"
        self.seed_note_label.setStyleSheet(f"color:{color};font-size:12px;border:none;background:transparent;")
        self.seed_note_label.setText(msg)
        self.seed_note_label.show()

    def _sync_seed_buttons(self, *, initialized: bool, overfit_stopped: bool = False) -> None:
        busy = bool(self._seed_training_busy)
        locked_by_autostop = bool(initialized and overfit_stopped)
        self.btn_seed_primary.setText(
            "Продолжить обучение (+320 шагов)" if initialized else "Создать зерно с нуля"
        )
        self.btn_seed_primary.setEnabled((not busy) and (not locked_by_autostop))
        self.btn_seed_bg.setEnabled((not busy) and (not locked_by_autostop))
        if locked_by_autostop:
            lock_tip = (
                "Текущий учебник усвоен без зубрёжки (Val-Loss Auto-Stop). "
                "Добавьте новые уроки от Учителя (35B) или нажмите «Новое зерно с нуля», "
                "чтобы продолжить обучение."
            )
            self.btn_seed_primary.setToolTip(lock_tip)
            self.btn_seed_bg.setToolTip(lock_tip)
        else:
            self.btn_seed_primary.setToolTip(
                "Запустить ещё 320 шагов обучения сети на текущем учебнике"
                if initialized
                else "Создать русский BPE-словарь 16384 и инициализировать случайные веса Skynet-Seed v0.3"
            )
            self.btn_seed_bg.setToolTip(
                "Мягкое фоновое обучение под защитой термостата NVML и Val-Loss Auto-Stop"
            )
        self.btn_seed_pause.setEnabled(busy)
        self.seed_teacher_topic_combo.setEnabled(not busy)
        self.btn_seed_teacher.setEnabled(not busy)
        self.btn_seed_clear_teacher.setEnabled(not busy)
        self.btn_seed_checkpoint.setEnabled((not busy) and initialized)
        self.btn_seed_open_chat.setEnabled((not busy) and initialized)
        self.btn_seed_reinit.setVisible(initialized)
        self.btn_seed_reinit.setEnabled(not busy)
        self.btn_arena_run.setEnabled(not busy)
        self.btn_exam_run.setEnabled(not busy)
        self.btn_exam_save_custom.setEnabled(not busy)
        self.exam_suite_combo.setEnabled(not busy)
        self.exam_target_combo.setEnabled(not busy)

    def _dismiss_seed_ckpt_undo_bar(self) -> None:
        self._seed_ckpt_undo_timer.stop()
        self._last_deleted_seed_checkpoint = None
        self.seed_ckpt_undo_bar.hide()
        has_rows = len(self._seed_ckpt_row_widgets) > 0
        self.seed_checkpoints_cap.setVisible(has_rows)
        self.seed_checkpoints_host.setVisible(has_rows)

    def _rebuild_seed_checkpoint_rows(self, frozen_list: list[dict]) -> None:
        while self.seed_checkpoints_layout.count() > 0:
            item = self.seed_checkpoints_layout.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._seed_ckpt_row_widgets.clear()

        undo_visible = not self.seed_ckpt_undo_bar.isHidden()
        show_block = bool(frozen_list) or undo_visible
        self.seed_checkpoints_cap.setVisible(show_block)
        self.seed_checkpoints_host.setVisible(bool(frozen_list))
        if not frozen_list:
            return

        sorted_ckpts = sorted(
            frozen_list,
            key=lambda d: (0 if d.get("pinned") else 1, -int(d.get("step") or 0), str(d.get("id") or "")),
        )
        for ck in sorted_ckpts:
            cid = str(ck.get("id") or "")
            disp = str(ck.get("display_name") or cid)
            step_n = int(ck.get("step") or 0)
            loss_v = float(ck.get("loss_current") or 0.0)
            vloss_v = float(ck.get("val_loss_current") or 0.0)
            sz_mib = float(ck.get("size_mib") or 0.0)
            vsz = int(ck.get("vocab_size") or 4096)
            is_pinned = bool(ck.get("pinned", False))

            row_frame = QFrame(self.seed_checkpoints_host)
            row_frame.setObjectName("SeedCheckpointRow")
            row_frame.setStyleSheet(
                "QFrame#SeedCheckpointRow { background-color: rgba(13, 25, 38, 195); "
                "border: 1px solid rgba(98, 206, 190, 52); border-radius: 8px; }"
            )
            rl = QHBoxLayout(row_frame)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(8)

            star_prefix = "★ " if is_pinned else ""
            val_part = f" · Val {vloss_v:.2f}" if vloss_v > 0.0 else ""
            info_lbl = QLabel(
                f"{star_prefix}{disp}  ·  Шаг {step_n}  ·  Loss {loss_v:.2f}{val_part}  ·  BPE {vsz}  ·  {sz_mib:.1f} МБ",
                row_frame,
            )
            info_lbl.setTextFormat(Qt.PlainText)
            info_lbl.setWordWrap(True)
            info_lbl.setStyleSheet(
                f"color:{'#9ef7e8' if is_pinned else '#dff3ef'};font-size:11.5px;font-weight:600;border:none;background:transparent;"
            )

            btn_pin = QPushButton("★ Закреплён" if is_pinned else "Закрепить", row_frame)
            btn_pin.setObjectName("QuickChip")
            btn_pin.setCheckable(True)
            btn_pin.setChecked(is_pinned)
            btn_pin.setCursor(Qt.PointingHandCursor)
            btn_pin.setEnabled(not self._seed_training_busy)
            btn_pin.clicked.connect(
                lambda _c=False, ck_id=cid, want=(not is_pinned): self.toggle_pin_seed_checkpoint(ck_id, want)
            )

            btn_del = QPushButton("Удалить", row_frame)
            btn_del.setObjectName("DangerBtn")
            btn_del.setCursor(Qt.PointingHandCursor)
            if is_pinned:
                btn_del.setEnabled(False)
                btn_del.setToolTip("Снимите закрепление ★, чтобы удалить этот чекпоинт")
            else:
                btn_del.setEnabled(not self._seed_training_busy)
                btn_del.setToolTip("Удалить чекпоинт во временную корзину (10 с на отмену)")
            btn_del.clicked.connect(lambda _c=False, ck_id=cid: self.delete_seed_checkpoint_by_id(ck_id))

            rl.addWidget(info_lbl, 1)
            rl.addWidget(btn_pin, 0)
            rl.addWidget(btn_del, 0)
            row_frame.checkpoint_id = cid  # type: ignore[attr-defined]
            row_frame.btn_pin = btn_pin  # type: ignore[attr-defined]
            row_frame.btn_delete = btn_del  # type: ignore[attr-defined]
            self.seed_checkpoints_layout.addWidget(row_frame)
            self._seed_ckpt_row_widgets.append(row_frame)

    def toggle_pin_seed_checkpoint(self, checkpoint_id: str, pinned: bool) -> bool:
        if self.desktop.host.closed or self._seed_training_busy:
            return False
        from skynet.nlu.skynet_seed_v2 import set_checkpoint_pinned

        prof = Path(self.desktop.host.profile.path).resolve()
        ok = set_checkpoint_pinned(prof, checkpoint_id, bool(pinned))
        if ok:
            state_word = "закреплён в основном меню мозга" if pinned else "откреплён в подменю снимков"
            self._set_seed_note(f"Чекпоинт {checkpoint_id} {state_word}.")
            self.refresh_seed_lab_view()
        return ok

    def delete_seed_checkpoint_by_id(self, checkpoint_id: str) -> bool:
        if self.desktop.host.closed or self._seed_training_busy:
            return False
        from skynet.nlu.skynet_seed_v2 import delete_frozen_checkpoint

        prof = Path(self.desktop.host.profile.path).resolve()
        shell = getattr(self.desktop, "modern_shell", None)
        cog = getattr(shell, "cognitive_core", None)
        if cog is not None and getattr(cog, "_own_seed_id", "") == checkpoint_id:
            cog.park(only_gpu=True)
        cp = getattr(shell, "chat_page", None)
        if cp is not None and getattr(cp, "_chat_own_seed_id", "") == checkpoint_id:
            cp.set_chat_brain_mode("own_seed", own_seed_id="skynet-seed-v0.1")

        deleted_meta = delete_frozen_checkpoint(prof, checkpoint_id)
        if deleted_meta is None:
            return False
        self._last_deleted_seed_checkpoint = deleted_meta
        disp = str(deleted_meta.get("display_name") or checkpoint_id)
        self.seed_ckpt_undo_label.setText(f"Чекпоинт удалён ({disp}).")
        self.seed_checkpoints_cap.show()
        self.seed_ckpt_undo_bar.show()
        self._seed_ckpt_undo_timer.start(10_000)
        self.refresh_seed_lab_view()
        return True

    def restore_deleted_seed_checkpoint(self) -> bool:
        if self.desktop.host.closed or self._seed_training_busy:
            return False
        snap = self._last_deleted_seed_checkpoint
        if not isinstance(snap, dict) or not snap.get("trash_token"):
            self._dismiss_seed_ckpt_undo_bar()
            return False
        from skynet.nlu.skynet_seed_v2 import restore_deleted_checkpoint

        prof = Path(self.desktop.host.profile.path).resolve()
        ok = restore_deleted_checkpoint(prof, str(snap["trash_token"]))
        self._dismiss_seed_ckpt_undo_bar()
        if ok:
            self._set_seed_note(f"Чекпоинт {snap.get('display_name') or snap.get('checkpoint_id')} восстановлен.")
        else:
            self._set_seed_note("Не удалось восстановить чекпоинт из временной корзины.", is_error=True)
        self.refresh_seed_lab_view()
        return ok

    def _refresh_seed_guide_content(self, state: dict | None = None) -> str:
        from skynet.nlu.skynet_seed_v2 import render_seed_lab_guide_markdown

        prof = None if self.desktop.host.closed else Path(self.desktop.host.profile.path).resolve()
        assets_root = getattr(self.desktop.port.assets, "root", None)
        st = state if isinstance(state, dict) else (self._get_seed_trainer().read_nursery_state() if self._get_seed_trainer() else {})
        md_text = render_seed_lab_guide_markdown(st, prof, assets_root=assets_root)
        self.seed_guide_html_label.setText(render_chat_markdown_html_v2(md_text))
        return md_text

    def toggle_seed_guide_panel(self, checked: bool) -> None:
        self.btn_seed_guide.updateGeometry()
        if checked:
            self._refresh_seed_guide_content()
        self.seed_guide_panel.setVisible(bool(checked))

    def _load_seed_curriculum_rows(self) -> list[dict]:
        from skynet.nlu.skynet_seed_curriculum_v2 import (
            INTENT_LABELS_RU,
            build_stage0_seed_curriculum_v2,
            load_teacher_lessons_v2,
        )

        rows: list[dict] = []
        base = build_stage0_seed_curriculum_v2()
        teach = (
            load_teacher_lessons_v2(Path(self.desktop.host.profile.path).resolve())
            if not self.desktop.host.closed
            else []
        )
        for item in (*teach, *base):
            src_lbl = f"Учитель ({item.teacher_model})" if item.source == "teacher" else "Базовый учебник"
            it_ru = INTENT_LABELS_RU.get(item.intent_tag, item.intent_tag)
            rows.append(
                {
                    "source": src_lbl,
                    "intent": item.intent_tag,
                    "intent_ru": it_ru,
                    "user_text": item.user_text,
                    "assistant_text": item.assistant_text,
                    "search_blob": f"{src_lbl} {item.intent_tag} {it_ru} {item.user_text} {item.assistant_text}".lower().replace("ё", "е"),
                }
            )
        self._seed_curriculum_cache_rows = rows
        return rows

    def _refresh_seed_curriculum_preview(self) -> int:
        rows = self._seed_curriculum_cache_rows or self._load_seed_curriculum_rows()
        q = " ".join(self.seed_curriculum_filter_input.text().lower().replace("ё", "е").split())
        matched = [r for r in rows if (not q or q in r["search_blob"])]
        shown = matched[:80]
        self.seed_curriculum_count_label.setText(
            f"Найдено: {len(matched)} из {len(rows)}" + (f" (показаны первые {len(shown)})" if len(matched) > len(shown) else "")
        )
        lines: list[str] = []
        for idx, r in enumerate(shown, 1):
            lines.append(
                f"{idx}. [{r['source']} · {r['intent_ru']} ({r['intent']})]\n"
                f"   Вопрос: {r['user_text']}\n"
                f"   Ответ:  {r['assistant_text']}"
            )
        self.seed_curriculum_view.setPlainText("\n\n".join(lines) if lines else "По вашему запросу примеров не найдено.")
        return len(matched)

    def toggle_seed_curriculum_panel(self, checked: bool) -> None:
        self.btn_seed_curriculum_viewer.updateGeometry()
        if checked:
            self._load_seed_curriculum_rows()
            self._refresh_seed_curriculum_preview()
        self.seed_curriculum_panel.setVisible(bool(checked))

    def open_seed_datasets_folder(self) -> bool:
        if self.desktop.host.closed:
            return False
        from skynet.nlu.skynet_seed_v2 import prepare_seed_nursery_files

        prof = Path(self.desktop.host.profile.path).resolve()
        prep = prepare_seed_nursery_files(prof, retrain_tokenizer=False)
        nursery_dir = Path(str(prep["seed_dir"])).parent
        opener = getattr(self, "_folder_opener_fn", None)
        try:
            if callable(opener):
                opener(nursery_dir)
            elif not getattr(self.desktop, "smoke", False):
                os.startfile(str(nursery_dir))
            self._set_seed_note(f"Папка датасетов и чекпоинтов питомника: {nursery_dir}")
            return True
        except OSError:
            self._set_seed_note("Не удалось открыть папку датасетов в Проводнике.", is_error=True)
            return False

    def _refresh_arena_combos(self) -> None:
        if self.desktop.host.closed:
            return
        from skynet.nlu.skynet_seed_v2 import list_arena_checkpoint_targets

        prof = Path(self.desktop.host.profile.path).resolve()
        targets = list_arena_checkpoint_targets(prof)
        prev_a = str(self.arena_combo_a.currentData() or "")
        prev_b = str(self.arena_combo_b.currentData() or "")

        for cb in (self.arena_combo_a, self.arena_combo_b):
            cb.blockSignals(True)
            cb.clear()
            for t in targets:
                cb.addItem(str(t["label"]), str(t["target_id"]))
            cb.blockSignals(False)

        if targets:
            idx_a = self.arena_combo_a.findData(prev_a)
            self.arena_combo_a.setCurrentIndex(idx_a if idx_a >= 0 else 0)
            idx_b = self.arena_combo_b.findData(prev_b)
            self.arena_combo_b.setCurrentIndex(idx_b if idx_b >= 0 else (len(targets) - 1))

    def toggle_seed_arena_panel(self, checked: bool) -> None:
        self.btn_seed_arena_toggle.updateGeometry()
        if checked:
            self._refresh_arena_combos()
            if not self.arena_question_input.text().strip():
                self.pick_random_unseen_arena_question()
        self.seed_arena_panel.setVisible(bool(checked))

    def pick_random_unseen_arena_question(self) -> str:
        from skynet.nlu.skynet_seed_curriculum_v2 import STAGE0_UNSEEN_EXAM_QUESTIONS

        if not STAGE0_UNSEEN_EXAM_QUESTIONS:
            return ""
        item = STAGE0_UNSEEN_EXAM_QUESTIONS[self._arena_exam_cursor % len(STAGE0_UNSEEN_EXAM_QUESTIONS)]
        self._arena_exam_cursor += 1
        q_txt = str(item["user_text"])
        self.arena_question_input.setText(q_txt)
        return q_txt

    def run_seed_checkpoint_arena(self) -> None:
        if self._seed_training_busy or self.desktop.host.closed:
            return
        q_txt = " ".join(self.arena_question_input.text().strip().split())
        if not q_txt:
            q_txt = self.pick_random_unseen_arena_question()
        ta_id = str(self.arena_combo_a.currentData() or "")
        tb_id = str(self.arena_combo_b.currentData() or "")
        if not ta_id or not tb_id:
            self._set_seed_note("Сначала создайте зерно Skynet-Seed для сравнения в Арене.", is_error=True)
            return

        from skynet.nlu.cognitive_core_v2 import resolve_active_tts_voice_gender_v2
        from skynet.nlu.skynet_seed_v2 import compare_seed_checkpoints_v1

        eff_g = "m" if resolve_active_tts_voice_gender_v2(dict(self.desktop.options)) == "male" else "f"
        prof = Path(self.desktop.host.profile.path).resolve()
        assets_root = getattr(self.desktop.port.assets, "root", None)
        tr = self._get_seed_trainer()
        st_now = tr.read_nursery_state() if tr is not None else {}
        init_flag = bool(st_now.get("initialized"))
        overfit_flag = bool(st_now.get("auto_stopped_overfit_guard", False))
        shell = getattr(self.desktop, "modern_shell", None)
        cog = getattr(shell, "cognitive_core", None) or getattr(self.desktop, "cognitive_core", None)

        self._seed_training_busy = True
        self.seed_status_pill.setText("Арена А vs Б…")
        self.arena_ans_a.setText("Генерирую ответ снимка А…")
        self.arena_ans_b.setText("Генерирую ответ снимка Б…")
        self._sync_seed_buttons(initialized=init_flag, overfit_stopped=overfit_flag)

        def _job() -> None:
            if cog is not None:
                try:
                    cog.park(only_gpu=True)
                except Exception:
                    pass
            res = compare_seed_checkpoints_v1(
                prof,
                ta_id,
                tb_id,
                q_txt,
                voice_gender=eff_g,
                assets_root=assets_root,
            )
            self._seed_bridge.finished.emit("arena", res)

        threading.Thread(target=_job, name="skynet-seed-arena", daemon=True).start()

    def _refresh_exam_targets(self) -> None:
        if self.desktop.host.closed:
            return
        from skynet.nlu.skynet_seed_v2 import list_arena_checkpoint_targets

        prof = Path(self.desktop.host.profile.path).resolve()
        targets = list_arena_checkpoint_targets(prof)
        prev_t = str(self.exam_target_combo.currentData() or "")
        self.exam_target_combo.blockSignals(True)
        self.exam_target_combo.clear()
        for t in targets:
            self.exam_target_combo.addItem(str(t["label"]), str(t["target_id"]))
        self.exam_target_combo.blockSignals(False)
        if targets:
            idx_t = self.exam_target_combo.findData(prev_t) if prev_t else self.exam_target_combo.findData("skynet-seed-v0.1")
            self.exam_target_combo.setCurrentIndex(idx_t if idx_t >= 0 else (len(targets) - 1))

    def _load_custom_blind_exam_into_editor(self) -> None:
        if self.desktop.host.closed:
            return
        from skynet.nlu.skynet_seed_v2 import load_custom_blind_exam_questions

        prof = Path(self.desktop.host.profile.path).resolve()
        qs = load_custom_blind_exam_questions(prof)
        self.exam_custom_edit.setPlainText("\n".join(str(q["user_text"]) for q in qs))

    def _on_exam_suite_changed(self, _idx: int = 0) -> None:
        is_custom = str(self.exam_suite_combo.currentData() or "golden") == "custom"
        if is_custom and not self.exam_custom_edit.toPlainText().strip():
            self._load_custom_blind_exam_into_editor()
        self.exam_custom_box.setVisible(is_custom)

    def toggle_seed_exam_panel(self, checked: bool) -> None:
        self.btn_seed_exam_toggle.updateGeometry()
        if checked:
            self._refresh_exam_targets()
            if not self.exam_custom_edit.toPlainText().strip():
                self._load_custom_blind_exam_into_editor()
            self._on_exam_suite_changed()
        self.seed_exam_panel.setVisible(bool(checked))

    def save_custom_blind_seed_exam(self) -> bool:
        if self._seed_training_busy or self.desktop.host.closed:
            return False
        from skynet.nlu.skynet_seed_v2 import save_custom_blind_exam_questions

        prof = Path(self.desktop.host.profile.path).resolve()
        raw = self.exam_custom_edit.toPlainText()
        res = save_custom_blind_exam_questions(prof, raw)
        if res.get("ok"):
            self._set_seed_note(
                f"Секретный экзамен сохранён ({res.get('count', 0)} вопр.) в custom_blind_exam.json (вне Git)."
            )
            return True
        err = str(res.get("error") or "invalid")
        msg = (
            "Список отклонён защитой DLP (обнаружен секретный ключ/токен)."
            if err == "dlp_secret_detected"
            else "Введите хотя бы один вопрос (по одному на строку)."
        )
        self._set_seed_note(msg, is_error=True)
        return False

    def open_seed_exam_timeline(self) -> bool:
        if self.desktop.host.closed:
            return False
        from skynet.nlu.skynet_seed_v2 import cognitive_exam_timeline_paths

        prof = Path(self.desktop.host.profile.path).resolve()
        md_p, csv_p = cognitive_exam_timeline_paths(prof)
        target_open = csv_p if csv_p.is_file() else (md_p if md_p.is_file() else csv_p.parent)
        opener = getattr(self, "_timeline_opener_fn", None) or getattr(self, "_folder_opener_fn", None)
        try:
            if callable(opener):
                opener(target_open)
            elif not getattr(self.desktop, "smoke", False):
                os.startfile(str(target_open))
            self._set_seed_note(f"Хроника экзаменов зрелости: {target_open}")
            return True
        except OSError:
            self._set_seed_note("Не удалось открыть файл хроники экзаменов.", is_error=True)
            return False

    def _on_seed_exam_progress(self, idx: int, total: int, item_obj: object) -> None:
        it = item_obj if isinstance(item_obj, dict) else {}
        phase = str(it.get("phase") or "judge")
        if phase == "answer":
            self.seed_status_pill.setText(f"Ответы {idx}/{total}…")
            self.exam_summary_label.setText(
                f"Фаза 1/2 · Ответ ученика {idx} из {total} (Ур.{it.get('level', 1)}, temperature = 0.1)…"
            )
        else:
            j_lbl = str(it.get("judge_model") or "Qwen3-8B")
            self.seed_status_pill.setText(f"Судья {idx}/{total}…")
            self.exam_summary_label.setText(
                f"Фаза 2/2 · Судья {j_lbl}: вопрос {idx}/{total} (Ур.{it.get('level', 1)}) → {it.get('points', 0)}/2 б. — {it.get('reason', '')}"
            )

    def run_seed_maturity_exam(self) -> None:
        if self._seed_training_busy or self.desktop.host.closed:
            return
        self._refresh_exam_targets()
        tgt_id = str(self.exam_target_combo.currentData() or "")
        if not tgt_id:
            self._set_seed_note("Сначала создайте зерно Skynet-Seed для прохождения Экзамена зрелости.", is_error=True)
            return

        from skynet.nlu.cognitive_core_v2 import resolve_active_tts_voice_gender_v2
        from skynet.nlu.skynet_seed_v2 import (
            parse_custom_blind_exam_text,
            run_cognitive_maturity_exam_v1,
            save_custom_blind_exam_questions,
        )

        suite_mode = str(self.exam_suite_combo.currentData() or "golden")
        prof = Path(self.desktop.host.profile.path).resolve()
        custom_qs = None
        if suite_mode == "custom":
            raw_ed = self.exam_custom_edit.toPlainText().strip()
            if raw_ed:
                saved_res = save_custom_blind_exam_questions(prof, raw_ed)
                if not saved_res.get("ok"):
                    self._set_seed_note("Не удалось запустить секретный экзамен: проверьте список вопросов.", is_error=True)
                    return
                custom_qs = parse_custom_blind_exam_text(raw_ed)

        voice_opts = dict(self.desktop.options)
        eff_g = "m" if resolve_active_tts_voice_gender_v2(voice_opts) == "male" else "f"
        assets_root = getattr(self.desktop.port.assets, "root", None)
        tr = self._get_seed_trainer()
        st_now = tr.read_nursery_state() if tr is not None else {}
        init_flag = bool(st_now.get("initialized"))
        overfit_flag = bool(st_now.get("auto_stopped_overfit_guard", False))
        shell = getattr(self.desktop, "modern_shell", None)
        cog = getattr(shell, "cognitive_core", None) or getattr(self.desktop, "cognitive_core", None)

        self._seed_training_busy = True
        self.seed_status_pill.setText("Экзамен 25×5…")
        self.exam_summary_label.setText(
            "Фаза 1/2: ответы Skynet-Seed (T=0.1) с полной выгрузкой из VRAM → Фаза 2/2: проверка смысла Судьёй Qwen (T=0.0)…"
        )
        self.exam_results_view.setPlainText("Идёт двухфазный честный экзамен (ученик Skynet-Seed → Экзаменатор Qwen + Hard Veto)…")
        self._sync_seed_buttons(initialized=init_flag, overfit_stopped=overfit_flag)

        def _job() -> None:
            res = run_cognitive_maturity_exam_v1(
                prof,
                target_id=tgt_id,
                suite_mode=suite_mode,
                custom_questions=custom_qs,
                voice_gender=eff_g,
                temperature=0.1,
                assets_root=assets_root,
                cognitive_core=cog,
                voice_options=voice_opts,
                on_progress=lambda i, n, row: self._seed_bridge.exam_progress.emit(i, n, row),
            )
            self._seed_bridge.finished.emit("maturity_exam", res)

        threading.Thread(target=_job, name="skynet-seed-maturity-exam", daemon=True).start()

    def _rebuild_seed_diary_cards(self, diary_entries: list[dict]) -> None:
        while self.seed_diary_layout.count() > 0:
            item = self.seed_diary_layout.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._seed_diary_widgets.clear()

        if not diary_entries:
            empty = QLabel(
                "Дневник пока пуст. Нажмите «Создать зерно с нуля», чтобы инициализировать случайные веса "
                "Skynet-Seed v0.1, зафиксировать честный «Шаг 0 · Рождение» и начать обучение на вашем ПК.",
                self.seed_diary_host,
            )
            empty.setObjectName("MutedNote")
            empty.setWordWrap(True)
            self.seed_diary_layout.addWidget(empty)
            self._seed_diary_widgets.append(empty)
            return

        # Milestone summary timeline bar (Step 0 -> Step 100 -> Step N)
        ms_frame = QFrame(self.seed_diary_host)
        ms_frame.setObjectName("SeedMilestoneStrip")
        ms_frame.setStyleSheet(
            "QFrame#SeedMilestoneStrip { background-color: rgba(16, 31, 46, 175); "
            "border: 1px solid rgba(112, 214, 198, 50); border-radius: 8px; }"
        )
        ms_lay = QHBoxLayout(ms_frame)
        ms_lay.setContentsMargins(10, 6, 10, 6)
        ms_parts = [
            f"Шаг {int(e.get('step', 0))} (Loss {float(e.get('loss', 0.0)):.2f})"
            for e in diary_entries
        ]
        ms_lbl = QLabel("Вехи взросления:  " + "  →  ".join(ms_parts), ms_frame)
        ms_lbl.setTextFormat(Qt.PlainText)
        ms_lbl.setWordWrap(True)
        ms_lbl.setStyleSheet("color:#9ef7e8;font-size:11.5px;font-weight:600;border:none;background:transparent;")
        ms_lay.addWidget(ms_lbl, 1)
        self.seed_diary_layout.addWidget(ms_frame)
        self._seed_diary_widgets.append(ms_frame)

        first_entry = diary_entries[0]
        last_entry = diary_entries[-1]
        first_step_val = int(first_entry.get("step", -1))
        last_step_val = int(last_entry.get("step", -2))
        first_loss_val = float(first_entry.get("loss", 0.0))
        last_loss_val = float(last_entry.get("loss", 0.0))
        target_mid_loss = 0.5 * (first_loss_val + last_loss_val)
        mid_candidates = [
            e
            for e in diary_entries[1:-1]
            if int(e.get("step", -3)) not in (first_step_val, last_step_val)
        ]
        mid_entry = (
            min(mid_candidates, key=lambda e: abs(float(e.get("loss", 0.0)) - target_mid_loss))
            if len(diary_entries) >= 3 and mid_candidates
            else None
        )

        first_samples = {str(s.get("probe_id") or i): s for i, s in enumerate(first_entry.get("samples") or ())}
        mid_samples = (
            {str(s.get("probe_id") or i): s for i, s in enumerate(mid_entry.get("samples") or ())}
            if mid_entry is not None
            else {}
        )
        last_list = list(last_entry.get("samples") or ())

        for idx, s_now in enumerate(last_list):
            pid = str(s_now.get("probe_id") or idx)
            s_zero = first_samples.get(pid, s_now)
            s_mid = mid_samples.get(pid)

            card = QFrame(self.seed_diary_host)
            card.setObjectName("SeedDiaryCard")
            card.setStyleSheet(
                "QFrame#SeedDiaryCard { background-color: rgba(10, 20, 31, 205); "
                "border: 1px solid rgba(110, 188, 178, 48); border-radius: 10px; }"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(5)

            q_title = str(s_now.get("title_ru") or f"Вопрос {idx + 1}")
            q_txt = str(s_now.get("user_text") or "")
            q_lbl = QLabel(f"{q_title} · «{q_txt}»", card)
            q_lbl.setTextFormat(Qt.PlainText)
            q_lbl.setWordWrap(True)
            q_lbl.setStyleSheet("color:#eaf4f2;font-size:12px;font-weight:700;border:none;background:transparent;")
            cl.addWidget(q_lbl)

            # Step 0 (Before — honest untrained random weights)
            z_step = int(first_entry.get("step", 0))
            z_loss = float(first_entry.get("loss", 0.0))
            z_ans = " ".join(str(s_zero.get("answer_text") or "").split())
            if len(z_ans) > 125:
                z_ans = z_ans[:124].rstrip() + "…"
            z_it_raw = str(s_zero.get("predicted_intent") or "").strip()
            z_it_cap = CoreChatPage._format_intent_caption_ru(z_it_raw) if z_it_raw else "Намерение: нет тега"
            before_lbl = QLabel(
                f"Шаг {z_step} · Рождение (Loss {z_loss:.2f} · {z_it_cap}):  «{z_ans or '(пустой лепет)'}»",
                card,
            )
            before_lbl.setTextFormat(Qt.PlainText)
            before_lbl.setWordWrap(True)
            before_lbl.setStyleSheet("color:#bfa39a;font-size:11.5px;border:none;background:transparent;")
            cl.addWidget(before_lbl)

            n_step = int(last_entry.get("step", 0))
            n_loss = float(last_entry.get("loss", 0.0))
            n_ans_full = " ".join(str(s_now.get("answer_text") or "").split())

            # Optional intermediate milestone (e.g. Step 100): omit if already identical to final answer & loss
            if (
                s_mid is not None
                and mid_entry is not None
                and int(mid_entry.get("step", -1)) not in (z_step, n_step)
            ):
                m_step = int(mid_entry.get("step", 0))
                m_loss = float(mid_entry.get("loss", 0.0))
                m_ans_full = " ".join(str(s_mid.get("answer_text") or "").split())
                if not (m_ans_full == n_ans_full and abs(m_loss - n_loss) < 0.05):
                    m_ans = m_ans_full[:124].rstrip() + "…" if len(m_ans_full) > 125 else m_ans_full
                    m_it_raw = str(s_mid.get("predicted_intent") or "").strip()
                    m_it_cap = (
                        CoreChatPage._format_intent_caption_ru(m_it_raw)
                        if m_it_raw
                        else "Намерение: формируется…"
                    )
                    mid_lbl = QLabel(
                        f"Шаг {m_step} · Формирование речи (Loss {m_loss:.2f} · {m_it_cap}):  «{m_ans}»",
                        card,
                    )
                    mid_lbl.setTextFormat(Qt.PlainText)
                    mid_lbl.setWordWrap(True)
                    mid_lbl.setStyleSheet("color:#d5dca8;font-size:11.5px;border:none;background:transparent;")
                    cl.addWidget(mid_lbl)

            # Latest trained step (After — clean Russian answer + human-readable intent badge)
            if n_step > z_step:
                n_it = str(s_now.get("predicted_intent") or "").strip()
                n_it_cap = (
                    CoreChatPage._format_intent_caption_ru(n_it)
                    if n_it
                    else "Намерение: —"
                )
                after_top = QHBoxLayout()
                after_top.setSpacing(6)
                step_tag = QLabel(f"Шаг {n_step} · Loss {n_loss:.2f}", card)
                step_tag.setTextFormat(Qt.PlainText)
                step_tag.setStyleSheet(
                    "color:#041614; background-color:#28c4ab; border-radius:5px; "
                    "padding:1px 7px; font-size:11px; font-weight:700;"
                )
                it_tag = QLabel(n_it_cap, card)
                it_tag.setTextFormat(Qt.PlainText)
                it_tag.setStyleSheet(
                    "color:#8df5e5; background-color:rgba(40, 196, 171, 26); "
                    "border:1px solid rgba(74, 224, 202, 76); border-radius:5px; "
                    "padding:1px 7px; font-size:11px; font-weight:600;"
                )
                after_top.addWidget(step_tag, 0)
                after_top.addWidget(it_tag, 0)
                after_top.addStretch(1)
                cl.addLayout(after_top)

                after_lbl = QLabel(f"«{n_ans_full}»", card)
                after_lbl.setTextFormat(Qt.PlainText)
                after_lbl.setWordWrap(True)
                after_lbl.setStyleSheet("color:#eaf8f5;font-size:12px;font-weight:600;border:none;background:transparent;")
                cl.addWidget(after_lbl)

            self.seed_diary_layout.addWidget(card)
            self._seed_diary_widgets.append(card)

    def refresh_seed_lab_view(self) -> dict:
        if self.desktop.host.closed:
            return {}
        tr = self._get_seed_trainer()
        if tr is None:
            return {}
        st = tr.read_nursery_state()
        init = bool(st.get("initialized"))
        step = int(st.get("step") or 0)
        vocab_sz = int(st.get("vocab_size") or 16384)
        cfg_d = st.get("config") if isinstance(st.get("config"), dict) else {}
        d_mod = int(cfg_d.get("d_model") or 0)
        if vocab_sz >= 16384 or d_mod >= 576:
            default_params = 44_838_720
            disp_ver = "Skynet-Seed v0.3"
        elif vocab_sz >= 12288 or d_mod >= 512:
            default_params = 29_893_120
            disp_ver = "Skynet-Seed v0.2"
        elif vocab_sz >= 8192:
            default_params = 12_587_904
            disp_ver = "Skynet-Seed v0.2"
        else:
            default_params = 11_015_040
            disp_ver = "Skynet-Seed v0.1"
        params = int(st.get("params_count") or default_params)
        disp_name = str(st.get("display_name") or disp_ver)
        toks = int(st.get("tokens_seen") or 0)
        l0 = float(st.get("loss_initial") or 0.0)
        lc = float(st.get("loss_current") or 0.0)
        vl0 = float(st.get("val_loss_initial") or 0.0)
        vlc = float(st.get("val_loss_current") or 0.0)
        overfit_stopped = bool(st.get("auto_stopped_overfit_guard", False))
        base_cnt = int(st.get("base_lessons_count") or 0)
        teach_cnt = int(st.get("teacher_lessons_count") or 0)
        frozen_list = list(st.get("frozen_checkpoints") or [])
        vram = float(st.get("vram_mib") or 0.0)
        temp_c = st.get("gpu_temp_c")
        if temp_c is None:
            shell = getattr(self.desktop, "modern_shell", None)
            tel = getattr(getattr(shell, "state", None), "telemetry", None)
            if tel is not None and getattr(tel, "gpu_temp_c", None) is not None:
                temp_c = tel.gpu_temp_c

        params_m = params / 1_000_000.0
        self.seed_card_cap.setText(f"СОБСТВЕННАЯ НЕЙРОСЕТЬ · ЛАБОРАТОРИЯ {disp_name.upper()}")
        self.seed_arch_label.setText(
            f"{disp_name} · RoPE-GQA-SwiGLU · {params_m:.2f} млн параметров (FP16, BPE {vocab_sz}, Dropout 0.08)"
        )
        ckpt_suffix = f" · Чекпоинтов: {len(frozen_list)}" if frozen_list else ""
        self.seed_progress_label.setText(
            f"Шагов: {step} · Прочитано токенов: {toks:,} · Учебник: {base_cnt} базовых + {teach_cnt} от Учителя{ckpt_suffix}".replace(",", " ")
        )
        if not init:
            self.seed_status_pill.setText("Ожидает рождения")
            self.seed_loss_label.setText(
                "Loss учебника: — · Проверочный Val Loss: — (нажмите «Создать зерно с нуля»)"
            )
            self.seed_loss_bar.setValue(0)
        else:
            if self._seed_training_busy:
                self.seed_status_pill.setText(f"Обучается · Шаг {step}")
            elif overfit_stopped:
                self.seed_status_pill.setText(f"Усвоено · Шаг {step}")
                if not self.seed_note_label.text().strip():
                    self._set_seed_note(
                        "Текущий учебник усвоен без зубрёжки (защита от переобучения). "
                        "Добавьте новые уроки от Учителя перед дальнейшей тренировкой."
                    )
            elif vram > 0.0:
                self.seed_status_pill.setText(f"Готова · Шаг {step}")
            else:
                self.seed_status_pill.setText(f"Шаг {step} · 0 МБ VRAM")
            if l0 > 0.0 and lc > 0.0 and step > 0:
                drop_x = l0 / max(0.01, lc)
                val_txt = f"{vlc:.2f}" if vlc > 0.0 else "—"
                guard_txt = " · Защита от зубрёжки (Auto-Stop)" if overfit_stopped else ""
                self.seed_loss_label.setText(
                    f"Loss учебника: {l0:.2f} → {lc:.2f} (↓ {drop_x:.1f}×) · Проверочный Val Loss: {val_txt}{guard_txt}"
                )
                pct = int(max(4.0, min(100.0, (1.0 - (lc / max(l0, 8.0))) * 100.0)))
                self.seed_loss_bar.setValue(pct)
            else:
                val0_txt = f"{vl0:.2f}" if vl0 > 0.0 else "—"
                self.seed_loss_label.setText(
                    f"Loss учебника (Шаг 0 · случайные веса): {l0:.2f} · Проверочный Val Loss: {val0_txt}"
                )
                self.seed_loss_bar.setValue(2)

        temp_txt = f"{float(temp_c):.0f} °C" if isinstance(temp_c, (int, float)) else "н/д"
        self.seed_hw_label.setText(
            f"Термостат GPU: {temp_txt} (авто-охлаждение >= 58 °C) · VRAM тренера: {vram:.1f} МБ"
        )
        self.btn_seed_clear_teacher.setVisible(teach_cnt > 0)
        self._sync_seed_buttons(initialized=init, overfit_stopped=overfit_stopped)
        self._rebuild_seed_checkpoint_rows(frozen_list)
        if not self.seed_guide_panel.isHidden():
            self._refresh_seed_guide_content(st)
        if not self.seed_curriculum_panel.isHidden():
            self._load_seed_curriculum_rows()
            self._refresh_seed_curriculum_preview()
        if not self.seed_arena_panel.isHidden():
            self._refresh_arena_combos()
        if not self.seed_exam_panel.isHidden():
            self._refresh_exam_targets()
        self._rebuild_seed_diary_cards(list(st.get("diary_entries") or ()))
        return st

    def _on_seed_primary_clicked(self) -> None:
        tr = self._get_seed_trainer()
        if tr is None or self._seed_training_busy:
            return
        st = tr.read_nursery_state()
        if not st.get("initialized"):
            self.create_seed_from_scratch()
        elif st.get("auto_stopped_overfit_guard"):
            self._set_seed_note(
                "Текущий учебник усвоен без зубрёжки (защита от переобучения). "
                "Добавьте новые уроки от Учителя перед дальнейшей тренировкой."
            )
            self._sync_seed_buttons(initialized=True, overfit_stopped=True)
        else:
            self.run_seed_training_steps(steps=320, background_loop=False)

    def create_seed_from_scratch(self) -> None:
        tr = self._get_seed_trainer()
        if tr is None or self._seed_training_busy:
            return
        self._seed_training_busy = True
        self._seed_bg_loop_active = False
        self.seed_status_pill.setText("Рождение зерна…")
        self._set_seed_note("Обучаю русский BPE-словарь (16384) и инициализирую случайные веса Skynet-Seed v0.3…")
        self._sync_seed_buttons(initialized=False)

        def _job() -> None:
            res = tr.init_from_scratch(seed=int(time.time()) & 0x7FFFFFFF)
            self._seed_bridge.finished.emit("init", res)

        threading.Thread(target=_job, name="skynet-seed-ui-init", daemon=True).start()

    def run_seed_training_steps(self, *, steps: int = 320, background_loop: bool = False) -> None:
        tr = self._get_seed_trainer()
        if tr is None or self._seed_training_busy:
            return
        st_cur = tr.read_nursery_state()
        if st_cur.get("initialized") and st_cur.get("auto_stopped_overfit_guard"):
            self._set_seed_note(
                "Текущий учебник усвоен без зубрёжки (защита от переобучения). "
                "Добавьте новые уроки от Учителя перед дальнейшей тренировкой."
            )
            self._sync_seed_buttons(initialized=True, overfit_stopped=True)
            return
        self._seed_training_busy = True
        self._seed_bg_loop_active = bool(background_loop)
        mode_lbl = "Фоновое обучение" if background_loop else f"Обучение (+{int(steps)} шагов)"
        self.seed_status_pill.setText(f"{mode_lbl}…")
        self._set_seed_note(f"{mode_lbl} запущено в холодном режиме под защитой термостата NVML и Val-Loss Auto-Stop…")
        self._sync_seed_buttons(initialized=True)

        def _job() -> None:
            if not background_loop:
                res = tr.train_steps(
                    steps=int(steps),
                    diary_milestones=[100, 320, 640, 960],
                    on_progress=lambda p: self._seed_bridge.progress.emit(p),
                )
                self._seed_bridge.finished.emit("train", res)
                return
            last_res: dict = {"ok": True, "paused": False}
            for _ in range(8):
                if not self._seed_bg_loop_active:
                    break
                last_res = tr.train_steps(
                    steps=160,
                    diary_milestones=[100, 320, 640, 960],
                    on_progress=lambda p: self._seed_bridge.progress.emit(p),
                )
                if (
                    not last_res.get("ok")
                    or last_res.get("paused")
                    or last_res.get("auto_stopped_overfit_guard")
                ):
                    break
            self._seed_bridge.finished.emit("bg_train", last_res)

        threading.Thread(target=_job, name="skynet-seed-ui-train", daemon=True).start()

    def start_seed_background_training(self) -> None:
        self.run_seed_training_steps(steps=160, background_loop=True)

    def pause_seed_training(self) -> None:
        self._seed_bg_loop_active = False
        tr = self._seed_trainer
        if tr is not None and tr.is_running():
            tr.pause_async()
            self._set_seed_note("Останавливаю текущий микро-батч (< 100 мс) с сохранением прогресса…")

    def on_external_voice_activity(self) -> bool:
        """Automatically pause background Seed training (< 100 ms) when the owner speaks into the microphone."""
        if not self._seed_training_busy:
            return False
        self._seed_bg_loop_active = False
        tr = self._seed_trainer
        if tr is not None and tr.is_running():
            tr.pause_async()
            self._set_seed_note("Обучение мягко поставлено на паузу на время вашего голосового обращения.")
            return True
        return False

    def on_external_gaming_load(self, game_level: str) -> bool:
        """Automatically pause / park Seed trainer to 0.0 MiB VRAM when a 3D game is running."""
        if game_level not in ("light_3d", "heavy_3d"):
            return False
        self._seed_bg_loop_active = False
        tr = self._seed_trainer
        if tr is None or not tr.is_running():
            return False
        if game_level == "heavy_3d":
            tr.park_async()
            self._set_seed_note("Обнаружена 3D-игра: тренер Skynet-Seed припаркован в 0.0 МБ VRAM.")
        else:
            tr.pause_async()
            self._set_seed_note("Обнаружена игра: фоновое обучение Skynet-Seed поставлено на паузу.")
        return True

    def request_seed_teacher_lessons(self) -> None:
        if self._seed_training_busy or self.desktop.host.closed:
            return
        shell = getattr(self.desktop, "modern_shell", None)
        cog = getattr(shell, "cognitive_core", None) or getattr(self.desktop, "cognitive_core", None)
        if cog is None or not cog.is_available():
            self._set_seed_note("Локальный Учитель (Qwen3.6-35B / 8B) сейчас недоступен.", is_error=True)
            return
        tr = self._get_seed_trainer()
        if tr is not None and tr.is_running():
            tr.park()

        selected_topic = str(self.seed_teacher_topic_combo.currentData() or "all")
        selected_topic_lbl = self.seed_teacher_topic_combo.currentText() or "Все темы"
        self._seed_training_busy = True
        self.seed_status_pill.setText("Генерация уроков Учителя…")
        self._set_seed_note(
            f"Учитель 35B генерирует и проверяет новые русские уроки по теме «{selected_topic_lbl}» через валидатор A2/DLP…"
        )
        self._sync_seed_buttons(initialized=bool(tr and tr.read_nursery_state().get("initialized")))
        prof = Path(self.desktop.host.profile.path).resolve()

        def _job() -> None:
            from skynet.nlu.skynet_seed_curriculum_v2 import generate_teacher_lessons_via_core_v2

            res = generate_teacher_lessons_via_core_v2(
                cog,
                prof,
                count=8,
                topic=selected_topic,
                preferred_brain="moe_35b",
            )
            self._seed_bridge.finished.emit("teacher", res)

        threading.Thread(target=_job, name="skynet-seed-teacher", daemon=True).start()

    def clear_seed_teacher_lessons(self) -> int:
        if self._seed_training_busy or self.desktop.host.closed:
            return 0
        from skynet.nlu.skynet_seed_curriculum_v2 import clear_teacher_lessons_v2

        removed = clear_teacher_lessons_v2(Path(self.desktop.host.profile.path).resolve())
        self._set_seed_note(f"Очищено уроков от Учителя: {removed}. Базовый Кристалл-Букварь сохранён.")
        self.refresh_seed_lab_view()
        return removed

    def freeze_seed_checkpoint(self) -> dict:
        tr = self._get_seed_trainer()
        if tr is None or self._seed_training_busy:
            return {"ok": False}
        res = tr.freeze_checkpoint()
        if res.get("ok"):
            cid = res.get("checkpoint_id")
            self._set_seed_note(f"Зафиксирован неизменяемый чекпоинт: {cid} (доступен в меню выбора мозга).")
        else:
            self._set_seed_note(f"Не удалось зафиксировать чекпоинт: {res.get('error')}", is_error=True)
        self.refresh_seed_lab_view()
        return res

    def open_seed_in_core_chat(self) -> None:
        tr = self._get_seed_trainer()
        if tr is not None and tr.is_running():
            # Park trainer so inference worker takes minimal clean VRAM
            tr.park_async()
        st = tr.read_nursery_state() if tr is not None else {}
        seed_id = str(st.get("id") or "skynet-seed-v0.1")
        self.open_seed_in_chat_requested.emit(seed_id)

    def _on_seed_train_progress(self, msg: dict) -> None:
        step = int(msg.get("step") or 0)
        loss = float(msg.get("loss") or 0.0)
        vloss = float(msg.get("val_loss") or 0.0)
        l0 = float(msg.get("loss_initial") or 8.3)
        toks = int(msg.get("tokens_seen") or 0)
        temp_c = msg.get("gpu_temp_c")
        vram = float(msg.get("vram_mib") or 0.0)
        cooling = bool(msg.get("thermostat_cooling"))
        self.seed_status_pill.setText(f"Обучается · Шаг {step}")
        drop_x = l0 / max(0.01, loss) if loss > 0.0 else 1.0
        val_txt = f"{vloss:.2f}" if vloss > 0.0 else "—"
        self.seed_loss_label.setText(
            f"Loss учебника: {l0:.2f} → {loss:.2f} (↓ {drop_x:.1f}×) · Проверочный Val Loss: {val_txt}"
        )
        pct = int(max(4.0, min(100.0, (1.0 - (loss / max(l0, 8.0))) * 100.0)))
        self.seed_loss_bar.setValue(pct)
        t_str = f"{float(temp_c):.0f} °C" if isinstance(temp_c, (int, float)) else "н/д"
        cool_note = " · охлаждение активное" if cooling else ""
        self.seed_hw_label.setText(f"Термостат GPU: {t_str}{cool_note} · VRAM тренера: {vram:.1f} МБ")
        self.seed_progress_label.setText(f"Шагов: {step} · Прочитано токенов: {toks:,}".replace(",", " "))

    def _on_seed_job_finished(self, kind: str, res_obj: object) -> None:
        self._seed_training_busy = False
        self._seed_bg_loop_active = False
        res = res_obj if isinstance(res_obj, dict) else {"ok": False, "error": "invalid_result"}
        if kind == "arena":
            if res.get("ok"):
                ra = res.get("a") if isinstance(res.get("a"), dict) else {}
                rb = res.get("b") if isinstance(res.get("b"), dict) else {}
                for r_side, t_lbl, m_lbl, a_lbl, prefix_s in (
                    (ra, self.arena_title_a, self.arena_meta_a, self.arena_ans_a, "Снимок А"),
                    (rb, self.arena_title_b, self.arena_meta_b, self.arena_ans_b, "Снимок Б"),
                ):
                    t_lbl.setText(f"{prefix_s} · {r_side.get('label') or '—'}")
                    it_raw = str(r_side.get("predicted_intent") or "").strip()
                    it_cap = CoreChatPage._format_intent_caption_ru(it_raw) if it_raw else "Намерение: нет тега"
                    calc_note = " · <|calc|>" if r_side.get("calc_used") else ""
                    m_lbl.setText(
                        f"{it_cap}{calc_note} · {float(r_side.get('tok_per_sec') or 0.0):.1f} ток/с "
                        f"(отклик {float(r_side.get('ttft_ms') or 0.0):.0f} мс)"
                    )
                    raw_arena_txt = str(r_side.get("text") or "(пустой ответ)")
                    wrapped_arena_txt = re.sub(r"(\S{32})(?=\S)", lambda m: m.group(1) + "\u200b", raw_arena_txt)
                    a_lbl.setText(wrapped_arena_txt)
                self._set_seed_note(f"Арена А vs Б завершена для вопроса: «{res.get('question', '')}».")
            else:
                self._set_seed_note(f"Ошибка сравнения в Арене: {res.get('error')}", is_error=True)
            self.refresh_seed_lab_view()
            return

        if kind == "maturity_exam":
            if res.get("ok"):
                self._seed_exam_last_report = res
                sc50 = int(res.get("score_50") or 0)
                st_ru = str(res.get("stage_ru") or "«Лепет»")
                judge_lbl = str(res.get("judge_model") or "Qwen3-8B")
                lvl_s = res.get("level_scores") if isinstance(res.get("level_scores"), dict) else {}
                lvl_txt = " · ".join(
                    f"Ур.{lv}: {lvl_s.get(lv, (0, 10))[0]}/{lvl_s.get(lv, (0, 10))[1]}"
                    for lv in range(1, 6)
                )
                self.exam_summary_label.setText(
                    f"Итог: {sc50} / 50 баллов · Стадия: {st_ru} · Судья: {judge_lbl}  |  {lvl_txt}"
                )
                rows_txt: list[str] = []
                for it in res.get("items") or ():
                    rows_txt.append(
                        f"[{int(it['index']):02d}] Ур.{it['level']} · Балл {it['points']}/2 ({it['reason']})\n"
                        f"  В: {it['question']}\n"
                        f"  О: {it['answer'] or '(пустой ответ)'}"
                    )
                self.exam_results_view.setPlainText("\n\n".join(rows_txt))
                self._set_seed_note(
                    f"Экзамен зрелости завершён: {sc50} / 50 ({st_ru}, Судья: {judge_lbl}). Летопись записана в cognitive_exam_timeline.md и .csv."
                )
            else:
                self.exam_summary_label.setText("Не удалось завершить Экзамен зрелости.")
                self._set_seed_note(f"Ошибка Экзамена зрелости: {res.get('error')}", is_error=True)
            self.refresh_seed_lab_view()
            return

        if not res.get("ok"):
            self._set_seed_note(f"Операция Skynet-Seed завершилась с ошибкой: {res.get('error')}", is_error=True)
        elif kind == "init":
            l0 = float(res.get("loss_initial") or 0.0)
            vl0 = float(res.get("val_loss_initial") or 0.0)
            vsz = int(res.get("vocab_size") or 16384)
            v_lbl = "Skynet-Seed v0.3" if vsz >= 16384 else ("Skynet-Seed v0.2" if vsz >= 8192 else "Skynet-Seed v0.1")
            self._set_seed_note(
                f"Зерно {v_lbl} рождено с нуля (Шаг 0, BPE {vsz}, Loss {l0:.2f}, Val Loss {vl0:.2f}). "
                "Нажмите «Продолжить обучение (+320 шагов)», чтобы вырастить осмысленную русскую речь."
            )
        elif kind in ("train", "bg_train"):
            step = int(res.get("step") or 0)
            lc = float(res.get("loss_current") or 0.0)
            vlc = float(res.get("val_loss_current") or 0.0)
            if res.get("auto_stopped_overfit_guard"):
                self._set_seed_note(
                    "Текущий учебник усвоен без зубрёжки (защита от переобучения). "
                    "Добавьте новые уроки от Учителя перед дальнейшей тренировкой."
                )
            elif res.get("paused"):
                self._set_seed_note(
                    f"Обучение поставлено на паузу на шаге {step} (Loss учебника {lc:.2f}, Val Loss {vlc:.2f})."
                )
            else:
                self._set_seed_note(
                    f"Обучение завершено: шаг {step}, Loss учебника {lc:.2f}, Проверочный Val Loss {vlc:.2f}. "
                    "Дневник взросления обновлён!"
                )
        elif kind == "teacher":
            added = int(res.get("added") or 0)
            rej = int(res.get("rejected") or 0)
            t_mod = str(res.get("teacher_model") or "Учителя")
            t_lbl = str(res.get("topic_label") or "Все темы")
            rej_note = f", отбраковано валидатором: {rej}" if rej > 0 else ""
            self._set_seed_note(
                f"Тема «{t_lbl}»: добавлено {added} проверенных уроков от {t_mod}{rej_note} "
                f"(всего уроков Учителя: {res.get('total_teacher_lessons', 0)})."
            )
        self.refresh_seed_lab_view()

    def shutdown(self) -> None:
        self._seed_bg_loop_active = False
        if self._seed_trainer is not None:
            try:
                self._seed_trainer.close()
            except Exception:
                pass
            self._seed_trainer = None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_memory_view()
        self.refresh_seed_lab_view()

    def set_section_filter(self, key: str) -> None:
        want = key if key in self.filter_buttons else "all"
        self._section_filter = want
        btn = self.filter_buttons.get(want)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)
        show_all = want == "all"
        self._seed_card.setVisible(show_all or want == "seed")
        self._memory_card.setVisible(show_all or want == "memory")
        self._alias_card.setVisible(show_all or want == "phrases")
        self._ph_card.setVisible(show_all or want == "phrases")
        self._f_card.setVisible(show_all or want == "phrases")
        self._sc_card.setVisible(show_all or want == "scenarios")
        self._q_card.setVisible(show_all or want == "queue")
        self._ex_card.setVisible(show_all or want == "queue")

    def _reset_meaning(self) -> None:
        self.meaning_combo.setCurrentIndex(0)
        self.note_label.setText("")

    @staticmethod
    def _is_standby_address_only(d) -> bool:
        return bool(
            d.worker is not None
            and d.stop_event is not None
            and getattr(d.stop_event, "kind", None) == "address"
        )

    @contextmanager
    def _paused_standby_address(self):
        d = self.desktop
        paused = False
        if self._is_standby_address_only(d):
            pause_fn = getattr(d, "pause_standby_address", None)
            if callable(pause_fn):
                paused = bool(pause_fn())
        try:
            yield paused
        finally:
            if paused and d.standby and not d.exiting and not d.host.closed:
                d.resume_audio()

    def fill_lesson(self, text: str) -> None:
        """Populate phrase lesson strictly WITHOUT pre-selecting meaning (voice-dialogue-media.md 33-34)."""
        if self._section_filter not in ("all", "phrases"):
            self.set_section_filter("phrases")
        clean = phrase_key(text) or text.strip()
        self.phrase_input.setText(clean)
        self.meaning_combo.setCurrentIndex(0)
        language = self.desktop.port.language
        suggestion = language.choice(text)
        if suggestion in PHRASE_ACTIONS and not language.suggestion(text):
            suggestion = None
        idx = self.meaning_combo.findData(suggestion) if suggestion else -1
        if idx > 0:
            meaning_title = self.meaning_combo.itemText(idx)
            self.note_label.setText(
                f"Возможный смысл по оценке NLU: {meaning_title}. Выберите действие вручную."
            )
        else:
            self.note_label.setText(
                "Проверьте фразу и выберите действие вручную. Пока ничего не сохранено."
            )

    def _on_context_changed(self) -> None:
        ctx = self.context_combo.currentData()
        if ctx and not self.desktop.host.closed:
            with self._paused_standby_address():
                try:
                    self.desktop.client.invoke("context", ctx)
                except Exception:
                    pass
                self.refresh()

    def _sync_queue_buttons(self) -> None:
        sel = len(self.queue_list.selectedItems()) == 1
        self.btn_use_example.setEnabled(sel)
        self.btn_withdraw_example.setEnabled(sel)

    def refresh(self) -> None:
        host = self.desktop.host
        if host.closed:
            return
        self.context_combo.blockSignals(True)
        idx = self.context_combo.findData(host.context)
        if idx >= 0:
            self.context_combo.setCurrentIndex(idx)
        self.context_combo.blockSignals(False)

        self.facts_list.clear()
        for fact in host.memory.records():
            val = phrase_label(fact["value"]) if fact["kind"] == "phrase" else fact["value"]
            ctx_idx = self.context_combo.findData(fact["context"])
            ctx_lbl = self.context_combo.itemText(ctx_idx) if ctx_idx >= 0 else fact["context"]
            if fact["kind"] == "alias":
                a_idx = self.app_combo.findData(val)
                val = self.app_combo.itemText(a_idx) if a_idx >= 0 else val
            elif fact["kind"] == "duration":
                val += " с"
            item = QListWidgetItem(f"{ctx_lbl}  ·  {fact['name']}  →  {val}")
            item.setData(Qt.UserRole, fact["id"])
            item.setToolTip(fact["id"])
            self.facts_list.addItem(item)

        self.queue_list.clear()
        try:
            self._queue_items = list(host.memory.examples.rows(host.context))
        except Exception:
            self._queue_items = []
        for ex in self._queue_items:
            self.queue_list.addItem(ex.text)
        self._sync_queue_buttons()
        self._refresh_scenarios()
        self._refresh_export_summary()
        self.refresh_memory_card()

    def _sync_scenario_buttons(self) -> None:
        item = self.scenarios_list.currentItem()
        has_sel = item is not None
        self.btn_toggle_scenario.setEnabled(has_sel)
        self.btn_delete_scenario.setEnabled(has_sel)
        sc = item.data(Qt.UserRole) if has_sel else None
        self.btn_run_scenario.setEnabled(bool(sc is not None and getattr(sc, "enabled", False)))

    def _refresh_scenarios(self) -> None:
        host = self.desktop.host
        if host.closed:
            return
        from skynet.nlu.scenarios_v2 import load_scenarios_v2

        selected_id = None
        cur_item = self.scenarios_list.currentItem()
        if cur_item is not None and cur_item.data(Qt.UserRole) is not None:
            selected_id = getattr(cur_item.data(Qt.UserRole), "id", None)
        self._scenarios = load_scenarios_v2(host.profile.path)
        self.scenarios_list.clear()
        ctx_labels = {"any": "Везде", "home": "Дома", "work": "На работе"}
        for sc in self._scenarios:
            state_lbl = "ВКЛ" if sc.enabled else "ВЫКЛ"
            ctx_lbl = ctx_labels.get(sc.context, sc.context)
            steps_preview = " → ".join(sc.steps)
            item = QListWidgetItem(
                f"[{state_lbl}]  {ctx_lbl}  ·  «{sc.trigger}» ({format_steps_ru(len(sc.steps))}): {steps_preview}"
            )
            item.setData(Qt.UserRole, sc)
            item.setToolTip(f"{sc.title} ({sc.id})")
            self.scenarios_list.addItem(item)
            if selected_id and sc.id == selected_id:
                self.scenarios_list.setCurrentItem(item)
        self._sync_scenario_buttons()

    def _refresh_export_summary(self) -> None:
        host = self.desktop.host
        if host.closed:
            return
        from skynet.nlu.lesson_export_v2 import approved_lessons_summary_v2

        try:
            counts = approved_lessons_summary_v2(host)
        except Exception:
            counts = {"approved_lessons": 0, "revoked_ids": 0, "approved_scenarios": 0}
        self.export_summary_label.setText(
            f"Одобрено привязок: {counts['approved_lessons']} · "
            f"Отозвано: {counts['revoked_ids']} · "
            f"Личных сценариев: {counts['approved_scenarios']}"
        )

    def save_personal_scenario(self) -> None:
        host = self.desktop.host
        if host.closed:
            return
        from skynet.nlu.scenarios_v2 import add_scenario_v2

        trigger_raw = self.scenario_trigger_input.text().strip()
        steps_raw = self.scenario_steps_input.toPlainText().strip()
        ctx = str(self.scenario_context_combo.currentData() or "any")
        try:
            sc = add_scenario_v2(
                host.profile.path,
                trigger_raw,
                steps_raw,
                context=ctx,
                now=host.clock(),
            )
        except ValueError as exc:
            self.scenario_note_label.setText(str(exc))
            return
        except OSError:
            self.scenario_note_label.setText("Не удалось сохранить файл сценариев.")
            return
        self.scenario_trigger_input.clear()
        self.scenario_steps_input.clear()
        self._refresh_scenarios()
        self._refresh_export_summary()
        self.scenario_note_label.setText(
            f"Сценарий «{sc.title}» сохранён ({format_steps_ru(len(sc.steps))}). "
            f"Запуск: «{sc.trigger}» или «включи {sc.trigger}»."
        )

    def run_selected_scenario(self) -> None:
        item = self.scenarios_list.currentItem()
        sc = item.data(Qt.UserRole) if item is not None else None
        if sc is None:
            return
        if not sc.enabled:
            self.scenario_note_label.setText("Сценарий отключён. Включите его перед запуском.")
            return
        self.scenario_run_requested.emit(sc.title, list(sc.steps))

    def toggle_selected_scenario(self) -> None:
        host = self.desktop.host
        item = self.scenarios_list.currentItem()
        sc = item.data(Qt.UserRole) if item is not None else None
        if sc is None or host.closed:
            return
        from skynet.nlu.scenarios_v2 import toggle_scenario_v2

        try:
            updated = toggle_scenario_v2(host.profile.path, sc.id)
        except (ValueError, OSError):
            self.scenario_note_label.setText("Не удалось изменить состояние сценария.")
            return
        if updated is not None:
            self._refresh_scenarios()
            self._refresh_export_summary()
            st_word = "включён" if updated.enabled else "отключён"
            self.scenario_note_label.setText(f"Сценарий «{updated.title}» {st_word}.")

    def delete_selected_scenario(self) -> None:
        host = self.desktop.host
        item = self.scenarios_list.currentItem()
        sc = item.data(Qt.UserRole) if item is not None else None
        if sc is None or host.closed:
            return
        from skynet.nlu.scenarios_v2 import delete_scenario_v2

        try:
            removed = delete_scenario_v2(host.profile.path, sc.id)
        except (ValueError, OSError):
            self.scenario_note_label.setText("Не удалось удалить сценарий.")
            return
        if removed:
            self._refresh_scenarios()
            self._refresh_export_summary()
            self.scenario_note_label.setText(f"Сценарий «{sc.title}» удалён.")

    def export_approved_lessons(self) -> None:
        host = self.desktop.host
        if host.closed:
            return
        from skynet.nlu.lesson_export_v2 import export_approved_lessons_v2

        try:
            out_path, doc = export_approved_lessons_v2(host, now=host.clock())
        except (ValueError, OSError):
            self.export_status_label.setText("Не удалось выполнить экспорт одобренных уроков.")
            return
        short_sha = str(doc.get("payload_sha256") or "")[:12]
        self._refresh_export_summary()
        self.export_status_label.setText(
            f"Экспортировано: {out_path.name} · SHA-256: {short_sha}…"
        )

    def open_exports_folder(self) -> None:
        host = self.desktop.host
        if host.closed:
            return
        from skynet.nlu.lesson_export_v2 import exports_dir

        folder = exports_dir(host.profile.path)
        try:
            _check_safe_local_dir(folder)
            folder.mkdir(parents=True, exist_ok=True)
            _check_safe_local_dir(folder)
            os.startfile(str(folder))
        except OSError:
            self.export_status_label.setText("Не удалось открыть папку экспорта.")
            return
        self.export_status_label.setText(f"Открыта папка экспорта: {folder.name}")

    def _hide_restore_fact(self) -> None:
        self._last_erased_fact = None
        self.btn_restore_fact.hide()

    def submit_short_binding(self) -> None:
        d = self.desktop
        if (d.worker and not self._is_standby_address_only(d)) or d.host.dictating():
            self.note_label.setText("Завершите текущий голосовой ввод перед сохранением.")
            return
        kind = self.kind_combo.currentData()
        name = self.short_name.text().strip()
        value = self.app_combo.currentData() if kind == "alias" else str(self.short_secs.value())
        if not name:
            self.note_label.setText("Введите короткое русское имя.")
            return
        with self._paused_standby_address():
            if getattr(d.host, "policy", "strict_lab") == "ergonomic":
                try:
                    res = d.client.invoke("teach_direct", kind, name, value)
                except ValueError:
                    self.note_label.setText("Проверьте тип, русское имя и значение.")
                    return
                if res.get("status") == "LEARNED":
                    self.short_name.clear()
                    self._hide_restore_fact()
                    self.refresh()
                    self.note_label.setText("Короткое имя сохранено в текущем контексте.")
                    self.state_refreshed.emit()
                    return
                if res.get("status") == "ASK":
                    self.note_label.setText("Подтвердите сохранение на карточке решения.")
                    self.decision_proposed.emit(f"Запомнить «{name}»", res)
                    return
                self.note_label.setText(str(res.get("message") or "Не удалось сохранить короткое имя."))
                return
            try:
                proposal = d.client.invoke("teach", kind, name, value)
            except ValueError:
                self.note_label.setText("Проверьте тип, русское имя и значение.")
                return
            self.note_label.setText("Подтвердите сохранение на карточке решения.")
            self.decision_proposed.emit(f"Запомнить «{name}»", proposal)

    def submit_phrase_binding(self) -> None:
        d = self.desktop
        key = self.meaning_combo.currentData()
        if (d.worker and not self._is_standby_address_only(d)) or not key or d.host.dictating():
            self.note_label.setText("Завершите ввод и выберите смысл фразы.")
            return
        value = str(self.phrase_duration.value()) if key == "SET_TIMER" else key
        phrase_raw = self.phrase_input.text()
        with self._paused_standby_address():
            if getattr(d.host, "policy", "strict_lab") == "ergonomic":
                try:
                    res = d.client.invoke("teach_direct", "phrase", phrase_raw, value)
                except ValueError as exc:
                    self.note_label.setText(
                        {
                            "already_bound": "Фраза уже занята. Сначала отзовите прежнюю привязку.",
                            "reserved_phrase": "Это уже команда. Выберите другую фразу.",
                        }.get(str(exc), "Выберите другую короткую фразу без команд, чисел и отрицания.")
                    )
                    return
                if res.get("status") == "LEARNED":
                    self.phrase_input.clear()
                    self._hide_restore_fact()
                    self.refresh()
                    self.note_label.setText("Фраза сохранена в текущем контексте.")
                    self.state_refreshed.emit()
                    return
                if res.get("status") == "ASK":
                    self.note_label.setText("Подтвердите привязку фразы на карточке решения.")
                    self.decision_proposed.emit(f"Личная фраза «{phrase_raw.strip()}»", res)
                    return
                self.note_label.setText(str(res.get("message") or "Не удалось сохранить фразу."))
                return
            try:
                proposal = d.client.invoke("teach", "phrase", phrase_raw, value)
            except ValueError as exc:
                self.note_label.setText(
                    {
                        "already_bound": "Фраза уже занята. Сначала отзовите прежнюю привязку.",
                        "reserved_phrase": "Это уже команда. Выберите другую фразу.",
                    }.get(str(exc), "Выберите другую короткую фразу без команд, чисел и отрицания.")
                )
                return
            self.note_label.setText("Подтвердите привязку фразы на карточке решения.")
            self.decision_proposed.emit(f"Личная фраза «{phrase_raw.strip()}»", proposal)

    def _review_queue_item(self, *, withdraw: bool) -> None:
        row_idx = self.queue_list.currentRow()
        if not 0 <= row_idx < len(self._queue_items):
            return
        item = self._queue_items[row_idx]
        d = self.desktop
        if (
            (d.worker and not self._is_standby_address_only(d))
            or d.host.closed
            or d.host.pending
            or d.port.background
        ):
            self.note_label.setText("Завершите текущую операцию перед разбором очереди.")
            return
        with self._paused_standby_address():
            try:
                verb = "withdraw_example" if withdraw else "use_example"
                proposal = d.client.invoke(verb, item)
            except (ValueError, OSError, sqlite3.Error):
                self.note_label.setText("Не удалось подготовить действие с примером.")
                return
            self.note_label.setText("Подтвердите действие с примером на карточке решения.")
            self.decision_proposed.emit(f"Пример «{item.text}»", proposal)

    def erase_selected(self) -> None:
        item = self.facts_list.currentItem()
        if not item:
            return
        fact_id = item.data(Qt.UserRole)
        matched = None
        for rec in self.desktop.host.memory.records():
            if rec.get("id") == fact_id:
                matched = dict(rec)
                break
        with self._paused_standby_address():
            try:
                self.desktop.client.invoke("erase", fact_id)
            except Exception:
                self.note_label.setText("Не удалось отозвать привязку.")
                return
            self._last_erased_fact = matched
            self.refresh()
            self.note_label.setText("Привязка отозвана")
            self.btn_restore_fact.setVisible(self._last_erased_fact is not None)
            self.state_refreshed.emit()

    def restore_last_erased(self) -> None:
        rec = self._last_erased_fact
        if not rec or self.desktop.host.closed:
            self._hide_restore_fact()
            return
        d = self.desktop
        kind = str(rec.get("kind") or "")
        target_ctx = str(rec.get("context") or "")
        name = str(rec.get("name") or "")
        value = str(rec.get("value") or "")
        prev_ctx = d.host.context
        switched = False
        with self._paused_standby_address():
            try:
                if target_ctx and target_ctx != prev_ctx:
                    d.client.invoke("context", target_ctx)
                    switched = True
                if getattr(d.host, "policy", "strict_lab") == "ergonomic":
                    res = d.client.invoke("teach_direct", kind, name, value)
                else:
                    prop = d.client.invoke("teach", kind, name, value)
                    if prop.get("status") == "ASK" and prop.get("nonce"):
                        res = d.client.invoke("approve", prop["nonce"])
                    else:
                        res = prop
            except Exception:
                self.note_label.setText("Не удалось восстановить привязку.")
                return
            finally:
                if switched and not d.host.closed:
                    try:
                        d.client.invoke("context", prev_ctx)
                    except Exception:
                        pass
            if res.get("status") == "LEARNED":
                self._hide_restore_fact()
                self.refresh()
                self.note_label.setText("Привязка восстановлена.")
                self.state_refreshed.emit()
            else:
                self.note_label.setText(str(res.get("message") or "Не удалось восстановить привязку."))

    def _memory_admin(self, cmd: str) -> None:
        with self._paused_standby_address():
            try:
                self.desktop.client.invoke(cmd)
                self.refresh()
                self.note_label.setText(
                    "Копия памяти сохранена." if cmd == "save" else "Память восстановлена из копии."
                )
                self.state_refreshed.emit()
            except Exception:
                self.note_label.setText("Не удалось выполнить операцию с копией памяти.")


USER_RECORDINGS_FOLDER_NAME = "SkynetVS Записи"
AUTOSAVE_RECORDING_SPOKEN = "Запись сохранена в папку Записи SkynetVS."
USER_SCREENSHOTS_FOLDER_NAME = "Снимки SkynetVS"
AUTOSAVE_SCREENSHOT_SPOKEN = "Снимок сохранён и скопирован в буфер обмена."


def user_recordings_dir() -> Path:
    try:
        base = win32.folder("documents")
    except Exception:
        base = Path.home() / "Documents"
    return Path(base) / USER_RECORDINGS_FOLDER_NAME


def user_screenshots_dir() -> Path:
    try:
        base = win32.folder("pictures")
    except Exception:
        base = Path.home() / "Pictures"
    return Path(base) / USER_SCREENSHOTS_FOLDER_NAME


def _check_safe_local_dir(folder: Path) -> None:
    if not folder.is_absolute() or ".." in folder.parts:
        raise OSError("invalid_path")
    for parent in (*reversed(folder.parents), folder):
        if os.path.lexists(parent):
            st = parent.lstat()
            if parent.is_symlink() or (getattr(st, "st_file_attributes", 0) & 1024):
                raise OSError("reparse_point")


def autosave_user_recording(
    source_path: Path,
    *,
    dest_dir: Path | None = None,
    now: float | None = None,
) -> Path | None:
    """Copy a sealed recording from profile.path into Документы\\SkynetVS Записи with a human filename."""
    src = Path(source_path)
    suffix = src.suffix.lower()
    if suffix not in (".m4a", ".mp4") or not src.is_file() or src.is_symlink():
        return None
    target_dir = Path(dest_dir) if dest_dir is not None else user_recordings_dir()
    tmp_path: Path | None = None
    try:
        _check_safe_local_dir(target_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        _check_safe_local_dir(target_dir)
        if not target_dir.is_dir():
            return None
        prefix = "Запись_экрана" if suffix == ".mp4" else "Запись_звука"
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(time.time() if now is None else now))
        tmp_path = target_dir / f".skynet-rec-{os.getpid()}-{time.monotonic_ns()}.tmp"
        with src.open("rb") as in_f, tmp_path.open("xb") as out_f:
            shutil.copyfileobj(in_f, out_f, 1024 * 1024)
            out_f.flush()
            os.fsync(out_f.fileno())
        for idx in range(1, 1000):
            name = f"{prefix}_{stamp}{suffix}" if idx == 1 else f"{prefix}_{stamp}_{idx}{suffix}"
            candidate = target_dir / name
            if os.path.lexists(candidate):
                continue
            try:
                os.rename(tmp_path, candidate)
                tmp_path = None
                return candidate
            except FileExistsError:
                continue
        return None
    except OSError:
        return None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def autosave_user_screenshot(
    source_path: Path,
    *,
    dest_dir: Path | None = None,
    now: float | None = None,
) -> Path | None:
    """Atomically copy a verified PNG screenshot into Изображения\\Снимки SkynetVS."""
    src = Path(source_path)
    if src.suffix.lower() != ".png" or not src.is_file() or src.is_symlink():
        return None
    target_dir = Path(dest_dir) if dest_dir is not None else user_screenshots_dir()
    tmp_path: Path | None = None
    try:
        _check_safe_local_dir(target_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        _check_safe_local_dir(target_dir)
        if not target_dir.is_dir():
            return None
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(time.time() if now is None else now))
        tmp_path = target_dir / f".skynet-shot-{os.getpid()}-{time.monotonic_ns()}.tmp"
        with src.open("rb") as in_f, tmp_path.open("xb") as out_f:
            shutil.copyfileobj(in_f, out_f, 1024 * 1024)
            out_f.flush()
            os.fsync(out_f.fileno())
        for idx in range(1, 1000):
            name = f"Снимок_{stamp}.png" if idx == 1 else f"Снимок_{stamp}_{idx}.png"
            candidate = target_dir / name
            if os.path.lexists(candidate):
                continue
            try:
                os.rename(tmp_path, candidate)
                tmp_path = None
                return candidate
            except FileExistsError:
                continue
        return None
    except OSError:
        return None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def copy_screenshot_to_clipboard(image_path: Path) -> bool:
    """Copy a verified PNG file into the Windows clipboard as a QImage."""
    app = QApplication.instance()
    if app is None:
        return False
    cb = app.clipboard()
    if cb is None:
        return False
    img = QImage(str(image_path))
    if img.isNull():
        return False
    cb.setImage(img)
    return True


class WindowsRecordingPage(QWidget):
    """Real Windows target/field selection, snapshot consent, recording controls, and profile library."""

    command_requested = Signal(str)
    start_recording_direct_requested = Signal(str)
    export_requested = Signal(str, object, object)
    cancel_background_requested = Signal()

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._syncing = False
        self._cached_monitors: list = []
        self._last_auto_export_stem: str = ""
        self._pending_pin = None
        self._pending_pin_target = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(scroll)
        body.setMinimumWidth(0)
        body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        title = QLabel("Окна и запись", body)
        title.setObjectName("PageTitle")
        title.setMinimumWidth(0)
        root.addWidget(title)

        # 1. Recording card on TOP (strictly isolated from general Settings — F06/R39!)
        r_card, rl = _card(body, spacing=8)
        r_cap = QLabel("ЗАПИСЬ ЭКРАНА И ЗВУКА", r_card)
        r_cap.setObjectName("SectionCap")
        r_cap.setWordWrap(True)
        r_cap.setMinimumWidth(0)
        rl.addWidget(r_cap)
        r_note = QLabel(
            "Отключение тумблера немедленно останавливает запись с этим источником. "
            "После включения нужных источников нажмите «Сохранить источники».",
            r_card,
        )
        r_note.setObjectName("MutedNote")
        r_note.setWordWrap(True)
        r_note.setMinimumWidth(0)
        rl.addWidget(r_note)

        self.chk_capture = _ThemedCheckBox("Разрешить запись в этом сеансе", r_card)
        self.chk_record_mic = _ThemedCheckBox("Включить микрофон записи", r_card)
        self.chk_loopback = _ThemedCheckBox("Включить системный звук", r_card)
        rl.addWidget(self.chk_capture)
        rl.addWidget(self.chk_record_mic)
        rl.addWidget(self.chk_loopback)

        self.btn_apply_recording = QPushButton("Сохранить источники", r_card)
        self.btn_apply_recording.setObjectName("PrimaryBtn")
        self.btn_apply_recording.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        rl.addWidget(self.btn_apply_recording, 0, Qt.AlignLeft)

        rec_sep = QFrame(r_card)
        rec_sep.setObjectName("DrawerDivider")
        rec_sep.setFixedHeight(1)
        rl.addWidget(rec_sep)

        from skynet import native as skynet_native

        m_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.monitor_combo = _WheelSafeComboBox(r_card)
        self.monitor_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.monitor_combo.setMinimumWidth(240)
        self.monitor_combo.setMaximumWidth(380)
        self.quality_combo = _WheelSafeComboBox(r_card)
        self.quality_combo.setMinimumWidth(0)
        for preset_id, preset_label, _mh, _fps in skynet_native.RECORDING_VIDEO_PRESETS:
            self.quality_combo.addItem(preset_label, preset_id)
        self.bitrate_combo = _WheelSafeComboBox(r_card)
        self.bitrate_combo.setMinimumWidth(0)
        for kbps in (96, 128, 192, 256, 320):
            self.bitrate_combo.addItem(f"{kbps} kbps", kbps * 1000)
        self.btn_refresh_monitors = QPushButton("Обновить экраны", r_card)
        m_row.addWidget(self.monitor_combo)
        m_row.addWidget(self.quality_combo)
        m_row.addWidget(self.bitrate_combo)
        m_row.addWidget(self.btn_refresh_monitors)
        rl.addLayout(m_row)

        self.recording_feedback = QLabel("", r_card)
        self.recording_feedback.setTextFormat(Qt.PlainText)
        self.recording_feedback.setWordWrap(True)
        self.recording_feedback.setMinimumWidth(0)
        self.recording_feedback.setStyleSheet("color:#8df5e5;font-size:12px;")
        rl.addWidget(self.recording_feedback)

        self.recording_folder_hint = QLabel(
            "Готовые записи сохраняются в Документы\\SkynetVS Записи",
            r_card,
        )
        self.recording_folder_hint.setObjectName("MutedNote")
        self.recording_folder_hint.setWordWrap(True)
        self.recording_folder_hint.setMinimumWidth(0)
        rl.addWidget(self.recording_folder_hint)

        act_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_rec_screen = QPushButton("Запись экрана", r_card)
        self.btn_rec_audio = QPushButton("Запись звука", r_card)
        self.btn_rec_stop = QPushButton("Остановить запись", r_card)
        self.btn_rec_stop.setObjectName("DangerBtn")
        self.btn_open_recordings_dir = QPushButton("Открыть папку записей", r_card)
        act_row.addWidget(self.btn_rec_screen)
        act_row.addWidget(self.btn_rec_audio)
        act_row.addWidget(self.btn_rec_stop)
        act_row.addWidget(self.btn_open_recordings_dir)
        rl.addLayout(act_row)
        root.addWidget(r_card)

        # 2. Profile Recordings Library & Modalless Export Card
        lib_card, ll = _card(body, spacing=8)
        lib_head = QHBoxLayout()
        lib_cap = QLabel("БИБЛИОТЕКА ЗАПИСЕЙ ПРОФИЛЯ", lib_card)
        lib_cap.setObjectName("SectionCap")
        lib_cap.setWordWrap(True)
        lib_cap.setMinimumWidth(0)
        self.btn_refresh_recordings = QPushButton("Обновить список", lib_card)
        lib_head.addWidget(lib_cap, 1)
        lib_head.addWidget(self.btn_refresh_recordings)
        ll.addLayout(lib_head)

        self.recordings_empty_label = QLabel(
            "Завершённых записей в профиле пока нет. После остановки проверенный файл появится здесь.",
            lib_card,
        )
        self.recordings_empty_label.setObjectName("MutedNote")
        self.recordings_empty_label.setWordWrap(True)
        self.recordings_empty_label.setMinimumWidth(0)
        ll.addWidget(self.recordings_empty_label)

        self.recordings_list = QListWidget(lib_card)
        self.recordings_list.setMinimumHeight(96)
        self.recordings_list.setMaximumHeight(160)
        ll.addWidget(self.recordings_list)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_lbl = QLabel("Имя копии:", lib_card)
        self.export_name_input = QLineEdit(lib_card)
        self.export_name_input.setMinimumWidth(0)
        self.export_name_input.setPlaceholderText("Имя файла без расширения")
        name_row.addWidget(name_lbl)
        name_row.addWidget(self.export_name_input, 1)
        ll.addLayout(name_row)

        exp_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_export_stand = QPushButton("Сохранить в папку экспорта", lib_card)
        self.btn_export_stand.setObjectName("PrimaryBtn")
        self.btn_export_as = QPushButton("Сохранить как…", lib_card)
        self.btn_open_folder = QPushButton("Папка профиля", lib_card)
        exp_row.addWidget(self.btn_export_stand)
        exp_row.addWidget(self.btn_export_as)
        exp_row.addWidget(self.btn_open_folder)
        ll.addLayout(exp_row)

        self.export_waiting_bar = QFrame(lib_card)
        self.export_waiting_bar.setObjectName("ClarifyCard")
        ew_lay = QHBoxLayout(self.export_waiting_bar)
        ew_lay.setContentsMargins(10, 6, 10, 6)
        ew_lay.setSpacing(8)
        self.export_waiting_label = QLabel("", self.export_waiting_bar)
        self.export_waiting_label.setTextFormat(Qt.PlainText)
        self.export_waiting_label.setWordWrap(True)
        self.export_waiting_label.setStyleSheet("color:#b6f2fa;font-weight:600;font-size:12px;")
        self.btn_cancel_export = QPushButton("Отменить экспорт", self.export_waiting_bar)
        self.btn_cancel_export.setObjectName("DangerBtn")
        ew_lay.addWidget(self.export_waiting_label, 1)
        ew_lay.addWidget(self.btn_cancel_export)
        self.export_waiting_bar.hide()
        ll.addWidget(self.export_waiting_bar)

        root.addWidget(lib_card)

        # 3. Target window, dictation & screenshots card (manual target window selection collapsible!)
        w_card, wl = _card(body, spacing=8)
        w_cap = QLabel("СНИМКИ, ДИКТОВКА И ЦЕЛЕВОЕ ОКНО", w_card)
        w_cap.setObjectName("SectionCap")
        w_cap.setWordWrap(True)
        w_cap.setMinimumWidth(0)
        wl.addWidget(w_cap)

        self.chk_screens = _ThemedCheckBox("Разрешить снимки экранов до выхода из помощника", w_card)
        wl.addWidget(self.chk_screens)
        s_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_shot_win = QPushButton("Снимок окна", w_card)
        self.btn_shot_main = QPushButton("Основной экран", w_card)
        self.btn_shot_all = QPushButton("Все экраны", w_card)
        self.btn_dict_on = QPushButton("Включить диктовку", w_card)
        self.btn_dict_off = QPushButton("Выключить диктовку", w_card)
        s_row.addWidget(self.btn_shot_win)
        s_row.addWidget(self.btn_shot_main)
        s_row.addWidget(self.btn_shot_all)
        s_row.addWidget(self.btn_dict_on)
        s_row.addWidget(self.btn_dict_off)
        wl.addLayout(s_row)

        self.btn_toggle_target_window = QPushButton("Ручное управление целевым окном и полем", w_card)
        self.btn_toggle_target_window.setObjectName("QuickChip")
        self.btn_toggle_target_window.setCheckable(True)
        self.btn_toggle_target_window.setChecked(False)
        self.btn_toggle_target_window.setIconSize(QSize(13, 13))
        self.btn_toggle_target_window.setIcon(make_icon("chevron_right", 13, "#b5d1cc"))
        wl.addWidget(self.btn_toggle_target_window, 0, Qt.AlignLeft)

        self.target_window_details = QWidget(w_card)
        twl = QVBoxLayout(self.target_window_details)
        twl.setContentsMargins(0, 4, 0, 0)
        twl.setSpacing(7)
        wl_note = QLabel(
            "Выберите окно для снимка, закрытия или диктовки. Выбор поля и переключение страниц "
            "не включают микрофон и не запускают захват.",
            self.target_window_details,
        )
        wl_note.setObjectName("MutedNote")
        wl_note.setWordWrap(True)
        wl_note.setMinimumWidth(0)
        twl.addWidget(wl_note)

        t_row = QHBoxLayout()
        t_row.setSpacing(8)
        self.targets_combo = _WheelSafeComboBox(self.target_window_details)
        self.targets_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.targets_combo.setMinimumContentsLength(14)
        self.targets_combo.setMinimumWidth(0)
        self.btn_refresh_windows = QPushButton("Обновить окна", self.target_window_details)
        t_row.addWidget(self.targets_combo, 1)
        t_row.addWidget(self.btn_refresh_windows)
        twl.addLayout(t_row)

        self.fields_combo = _WheelSafeComboBox(self.target_window_details)
        self.fields_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fields_combo.setMinimumContentsLength(14)
        self.fields_combo.setMinimumWidth(0)
        self.fields_combo.addItem("Выберите поле для ввода", None)
        twl.addWidget(self.fields_combo)

        self.program_note = QLabel("Дополнительная программа не выбрана.", self.target_window_details)
        self.program_note.setObjectName("MutedNote")
        self.program_note.setTextFormat(Qt.PlainText)
        self.program_note.setWordWrap(True)
        self.program_note.setMinimumWidth(0)
        twl.addWidget(self.program_note)

        p_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_pin_prog = QPushButton("Дать имя программе…", self.target_window_details)
        self.btn_forget_prog = QPushButton("Забыть программу", self.target_window_details)
        p_row.addWidget(self.btn_pin_prog)
        p_row.addWidget(self.btn_forget_prog)
        twl.addLayout(p_row)

        # Inline modalless program binding panel (hidden by default)
        self.pin_panel = QFrame(self.target_window_details)
        self.pin_panel.setObjectName("DecisionCard")
        pin_lay = QVBoxLayout(self.pin_panel)
        pin_lay.setContentsMargins(10, 7, 10, 7)
        pin_lay.setSpacing(6)
        pin_in_row = QHBoxLayout()
        pin_in_row.setSpacing(8)
        self.pin_name_input = QLineEdit(self.pin_panel)
        self.pin_name_input.setMinimumWidth(0)
        self.pin_name_input.setPlaceholderText("Одно русское слово (3–24 буквы), например «маяк»")
        self.btn_pin_check = QPushButton("Проверить программу", self.pin_panel)
        self.btn_pin_confirm = QPushButton("Связать до выхода", self.pin_panel)
        self.btn_pin_confirm.setObjectName("ApproveBtn")
        self.btn_pin_confirm.setEnabled(False)
        self.btn_pin_cancel = QPushButton("Отмена", self.pin_panel)
        pin_in_row.addWidget(self.pin_name_input, 1)
        pin_in_row.addWidget(self.btn_pin_check)
        pin_in_row.addWidget(self.btn_pin_confirm)
        pin_in_row.addWidget(self.btn_pin_cancel)
        self.pin_preview_label = QLabel("", self.pin_panel)
        self.pin_preview_label.setTextFormat(Qt.PlainText)
        self.pin_preview_label.setWordWrap(True)
        self.pin_preview_label.setMinimumWidth(0)
        self.pin_preview_label.setStyleSheet("color:#ffe3a8;font-size:11.5px;")
        pin_lay.addLayout(pin_in_row)
        pin_lay.addWidget(self.pin_preview_label)
        self.pin_panel.hide()
        twl.addWidget(self.pin_panel)

        self.target_window_details.hide()
        wl.addWidget(self.target_window_details)

        def _toggle_tw(checked: bool) -> None:
            self.target_window_details.setVisible(bool(checked))
            self.btn_toggle_target_window.setIcon(
                make_icon("chevron_down" if checked else "chevron_right", 13, "#9af8e8" if checked else "#b5d1cc")
            )

        self.btn_toggle_target_window.toggled.connect(_toggle_tw)
        root.addWidget(w_card)
        root.addStretch(1)

        # Wire events
        self.btn_refresh_windows.clicked.connect(self.refresh_windows)
        self.targets_combo.currentIndexChanged.connect(self._on_target_changed)
        self.fields_combo.currentIndexChanged.connect(self._on_field_changed)
        self.btn_pin_prog.clicked.connect(self._on_pin_program)
        self.btn_pin_check.clicked.connect(self._prepare_pin_preview)
        self.btn_pin_confirm.clicked.connect(self._commit_pin_program)
        self.btn_pin_cancel.clicked.connect(self._cancel_pin_panel)
        self.pin_name_input.textChanged.connect(self._reset_pin_preview)
        self.btn_forget_prog.clicked.connect(self._on_forget_program)
        self.btn_dict_on.clicked.connect(lambda: self.command_requested.emit("включи диктовку"))
        self.btn_dict_off.clicked.connect(lambda: self.command_requested.emit("выключи диктовку"))
        self.chk_screens.toggled.connect(self._on_screens_toggled)
        self.btn_shot_win.clicked.connect(lambda: self.command_requested.emit("сделай снимок выбранного окна"))
        self.btn_shot_main.clicked.connect(lambda: self.command_requested.emit("сделай снимок основного экрана"))
        self.btn_shot_all.clicked.connect(lambda: self.command_requested.emit("сделай снимок всех экранов"))

        for key, chk in (
            ("capture", self.chk_capture),
            ("record_mic", self.chk_record_mic),
            ("loopback", self.chk_loopback),
        ):
            chk.toggled.connect(lambda checked, k=key: self._on_capture_toggle(k, checked))
        self.btn_refresh_monitors.clicked.connect(lambda: self.refresh_monitors(preserve_selection=True))
        self.monitor_combo.currentIndexChanged.connect(self._on_recording_format_combo_changed)
        self.quality_combo.currentIndexChanged.connect(self._on_recording_format_combo_changed)
        self.bitrate_combo.currentIndexChanged.connect(self._on_recording_format_combo_changed)
        self.btn_apply_recording.clicked.connect(self.apply_recording_settings)
        self.btn_rec_screen.clicked.connect(
            lambda: self._start_recording_from_card("START_SCREEN_RECORDING")
        )
        self.btn_rec_audio.clicked.connect(
            lambda: self._start_recording_from_card("START_AUDIO_RECORDING")
        )
        self.btn_rec_stop.clicked.connect(self._on_stop_recording_clicked)
        self.btn_open_recordings_dir.clicked.connect(self.open_recordings_folder)
        self.btn_open_folder.clicked.connect(lambda: self.command_requested.emit("открой папку стенда"))
        self.btn_refresh_recordings.clicked.connect(self.refresh_recordings)
        self.recordings_list.currentItemChanged.connect(self._on_recording_selected)
        self.btn_export_stand.clicked.connect(self.export_to_folder)
        self.btn_export_as.clicked.connect(self.export_save_as)
        self.btn_cancel_export.clicked.connect(self.cancel_background_requested)

        self.sync_from_options()
        self.refresh_recordings()
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_monitors(preserve_selection=True)

    def _current_recording_prefs(self) -> dict[str, object]:
        from skynet import native as skynet_native

        prof_path = None if self.desktop.host.closed else self.desktop.host.profile.path
        return skynet_native.effective_recording_prefs(
            prof_path,
            self.desktop.options,
            smoke=bool(getattr(self.desktop, "smoke", False)),
        )

    def refresh_monitors(self, *, preserve_selection: bool = True) -> None:
        from skynet import native as skynet_native

        mons = skynet_native.enumerate_display_monitors()
        self._cached_monitors = list(mons)
        if preserve_selection and self.monitor_combo.count() > 0:
            want_id = str(self.monitor_combo.currentData() or "primary")
        else:
            want_id = str(self._current_recording_prefs().get("monitor_id") or "primary")
        resolved = skynet_native.resolve_display_monitor(want_id, mons)
        prev_sync = self._syncing
        self._syncing = True
        try:
            self.monitor_combo.clear()
            for mon in mons:
                self.monitor_combo.addItem(f"Экран: {mon.label}", mon.id)
            idx = self.monitor_combo.findData(resolved.id)
            self.monitor_combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._syncing = prev_sync

    def sync_from_options(self) -> None:
        self._syncing = True
        try:
            opts = self.desktop.options
            prefs = self._current_recording_prefs()
            self.refresh_monitors(preserve_selection=False)
            self.chk_screens.setChecked(bool(self.desktop.port.screens))
            self.chk_capture.setChecked(bool(opts.get("capture", False)))
            self.chk_record_mic.setChecked(bool(opts.get("record_mic", False)))
            self.chk_loopback.setChecked(bool(opts.get("loopback", False)))
            q_idx = self.quality_combo.findData(prefs.get("video_preset", "720p_15"))
            self.quality_combo.setCurrentIndex(q_idx if q_idx >= 0 else max(0, self.quality_combo.findData("720p_15")))
            b_idx = self.bitrate_combo.findData(prefs.get("audio_bitrate", 128000))
            self.bitrate_combo.setCurrentIndex(b_idx if b_idx >= 0 else max(0, self.bitrate_combo.findData(128000)))
            self.program_note.setText(self.desktop.program_note.text())
        finally:
            self._syncing = False

    def refresh_windows(self) -> None:
        self._syncing = True
        try:
            self.targets_combo.clear()
            self.targets_combo.addItem("Не выбрано", None)
            try:
                for t in win32.windows():
                    self.targets_combo.addItem(self.desktop.port.caption(t)[:100], t)
            except Exception:
                self.recording_feedback.setText("Не удалось получить список окон Windows.")
        finally:
            self._syncing = False

    def _on_target_changed(self) -> None:
        if self._syncing:
            return
        self._cancel_pin_panel()
        self.desktop.cancel()
        target = self.targets_combo.currentData()
        self.desktop.port.target = target
        self._syncing = True
        try:
            self.fields_combo.clear()
            self.fields_combo.addItem("Выберите поле для ввода", None)
            if target:
                try:
                    for field in win32.editors(target):
                        self.fields_combo.addItem(win32.field_name(field), field)
                    if self.fields_combo.count() == 2:
                        self.fields_combo.setCurrentIndex(1)
                except Exception:
                    self.recording_feedback.setText("Окно изменилось. Обновите список окон.")
        finally:
            self._syncing = False
        if self.fields_combo.currentData() is not None:
            self.desktop.port.choose_field(self.fields_combo.currentData())

    def _on_field_changed(self) -> None:
        if self._syncing:
            return
        self.desktop.cancel()
        self.desktop.port.choose_field(self.fields_combo.currentData())

    def _reset_pin_preview(self) -> None:
        self._pending_pin = None
        self._pending_pin_target = None
        self.btn_pin_confirm.setEnabled(False)

    def _cancel_pin_panel(self) -> None:
        self._reset_pin_preview()
        self.pin_name_input.clear()
        self.pin_preview_label.clear()
        self.pin_panel.hide()

    def _on_pin_program(self) -> None:
        self.desktop.cancel()
        try:
            self.desktop.port.window()
        except Exception:
            self._cancel_pin_panel()
            self.program_note.setText("Сначала выберите целевое окно локальной программы в списке выше.")
            return
        self._reset_pin_preview()
        self.pin_preview_label.setText(
            "Введите одно русское слово (3–24 буквы) и нажмите «Проверить программу»."
        )
        self.pin_panel.show()
        self.pin_name_input.setFocus()

    def _prepare_pin_preview(self) -> None:
        from skynet.applications import Pin

        self._reset_pin_preview()
        try:
            target = self.desktop.port.window()
            name = self.pin_name_input.text().strip().lower().replace("ё", "е")
            pin = Pin.from_window(name, target)
        except Exception:
            self.pin_preview_label.setText(
                "Привязка не подготовлена. Проверьте русское имя и выбранное окно локальной программы вне Windows."
            )
            return
        self._pending_pin = pin
        self._pending_pin_target = target
        self.pin_preview_label.setText(
            f"Связать «{pin.name}» с программой до выхода?\n"
            f"{pin.path}\nSHA-256 · {pin.version[-1]}\n"
            "Запуск без аргументов. Доверяйте только знакомой программе."
        )
        self.btn_pin_confirm.setEnabled(True)

    def _commit_pin_program(self) -> None:
        from skynet.profile import check

        pin = self._pending_pin
        target = self._pending_pin_target
        if pin is None or target is None:
            return
        try:
            check(self.desktop.port.window() == target, "changed")
            self.desktop.client.invoke("program", pin)
            self._syncing = True
            try:
                self.targets_combo.setCurrentIndex(0)
            finally:
                self._syncing = False
            msg = (
                f"{pin.path.name} · «Открой программу по имени {pin.name}». "
                f"Для закрытия её нового окна — «Закрой программу по имени {pin.name}»."
            )
            self.desktop.program_note.setText(msg)
            self.program_note.setText(msg)
            self._cancel_pin_panel()
        except Exception:
            self.program_note.setText("Привязка не изменена. Окно изменилось или недоступно.")
            self._cancel_pin_panel()

    def _on_forget_program(self) -> None:
        self._cancel_pin_panel()
        self.desktop.forget_program()
        self.program_note.setText(self.desktop.program_note.text())

    def _on_screens_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self.desktop.screen_access(checked)

    def _on_capture_toggle(self, key: str, checked: bool) -> None:
        if self._syncing:
            return
        self.recording_feedback.clear()
        self.desktop.capture_access(key, checked)

    def _on_recording_format_combo_changed(self, _index: int = -1) -> None:
        """Persist monitor/preset/bitrate immediately without mutating security toggles (F06/R39)."""
        if self._syncing or self.desktop.host.closed:
            return
        if self.monitor_combo.count() == 0 or self.quality_combo.count() == 0 or self.bitrate_combo.count() == 0:
            return
        from skynet import native as skynet_native

        d = self.desktop
        mon_id = str(self.monitor_combo.currentData() or "primary")
        preset = str(self.quality_combo.currentData() or "720p_15")
        audio_bps = int(self.bitrate_combo.currentData() or 128000)
        try:
            skynet_native.save_recording_prefs(
                d.host.profile.path,
                monitor_id=mon_id,
                video_preset=preset,
                audio_bitrate=audio_bps,
                smoke=bool(getattr(d, "smoke", False)),
            )
        except (OSError, ValueError):
            return
        classic_q = skynet_native.classic_quality_for_preset(preset)
        classic_bps = skynet_native.classic_bitrate_for_audio_bps(audio_bps)
        d.options["quality"] = classic_q
        d.options["bitrate"] = classic_bps
        qw = d.widgets.get("quality")
        bw = d.widgets.get("bitrate")
        if qw is not None:
            qw.blockSignals(True)
            try:
                qw.setCurrentIndex(max(0, qw.findData(classic_q)))
            finally:
                qw.blockSignals(False)
        if bw is not None:
            bw.blockSignals(True)
            try:
                bw.setCurrentIndex(max(0, bw.findData(classic_bps)))
            finally:
                bw.blockSignals(False)

    def apply_recording_settings(self) -> None:
        """Apply ONLY recording options atomically via Desktop.save(recording=True) (F06/R39)."""
        from skynet import native as skynet_native
        from skynet.voice import trace_log

        d = self.desktop
        mon_id = str(self.monitor_combo.currentData() or "primary")
        preset = str(self.quality_combo.currentData() or "720p_15")
        audio_bps = int(self.bitrate_combo.currentData() or 128000)
        classic_q = skynet_native.classic_quality_for_preset(preset)
        classic_bps = skynet_native.classic_bitrate_for_audio_bps(audio_bps)
        d.widgets["capture"].blockSignals(True)
        d.widgets["record_mic"].blockSignals(True)
        d.widgets["loopback"].blockSignals(True)
        try:
            d.widgets["capture"].setChecked(self.chk_capture.isChecked())
            d.widgets["record_mic"].setChecked(self.chk_record_mic.isChecked())
            d.widgets["loopback"].setChecked(self.chk_loopback.isChecked())
            d.widgets["quality"].setCurrentIndex(max(0, d.widgets["quality"].findData(classic_q)))
            d.widgets["bitrate"].setCurrentIndex(max(0, d.widgets["bitrate"].findData(classic_bps)))
        finally:
            d.widgets["capture"].blockSignals(False)
            d.widgets["record_mic"].blockSignals(False)
            d.widgets["loopback"].blockSignals(False)
        d.save(recording=True)
        saved_msg = d.recording_saved.text()
        if not d.host.closed and saved_msg == "Настройки записи применены":
            try:
                skynet_native.save_recording_prefs(
                    d.host.profile.path,
                    monitor_id=mon_id,
                    video_preset=preset,
                    audio_bitrate=audio_bps,
                    smoke=bool(getattr(d, "smoke", False)),
                )
            except (OSError, ValueError):
                pass
            trace_log(
                "[ЗАПИСЬ]",
                f"настройки применены · экран={mon_id} · пресет={preset} · аудио={audio_bps // 1000} kbps "
                f"· захват={'да' if self.chk_capture.isChecked() else 'нет'} "
                f"· микр={'да' if self.chk_record_mic.isChecked() else 'нет'} "
                f"· сист={'да' if self.chk_loopback.isChecked() else 'нет'}",
            )
        self.recording_feedback.setText(saved_msg)

    def _start_recording_from_card(self, skill: str) -> None:
        from skynet import native as skynet_native

        d = self.desktop
        if (
            not d.host.closed
            and d.port.recorder.proc is None
            and not d.starting_capture()
            and not d.port.finalizing
        ):
            opts = d.options
            prefs = self._current_recording_prefs()
            cur_mon = skynet_native.resolve_display_monitor(
                str(prefs.get("monitor_id") or "primary"),
                self._cached_monitors or None,
            ).id
            card_differs = (
                (self.chk_capture.isChecked() and not bool(opts.get("capture", False)))
                or (self.chk_record_mic.isChecked() and not bool(opts.get("record_mic", False)))
                or (self.chk_loopback.isChecked() and not bool(opts.get("loopback", False)))
                or str(self.monitor_combo.currentData() or "primary") != cur_mon
                or str(self.quality_combo.currentData() or "720p_15") != str(prefs.get("video_preset") or "720p_15")
                or int(self.bitrate_combo.currentData() or 128000) != int(prefs.get("audio_bitrate") or 128000)
            )
            if card_differs and (self.chk_capture.isChecked() or not bool(opts.get("capture", False))):
                self.apply_recording_settings()
        self.start_recording_direct_requested.emit(skill)

    def _on_stop_recording_clicked(self) -> None:
        if self.desktop.starting_capture():
            self.cancel_background_requested.emit()
            return
        if (
            self.desktop.port.recorder.proc
            and not self.desktop.port.finalizing
            and not self.desktop.port.recorder.closing
        ):
            self.command_requested.emit("останови запись")
            return
        if not self.desktop.port.finalizing and not self.desktop.port.recorder.closing:
            self.recording_feedback.setText("Активной записи нет.")

    def open_recordings_folder(self) -> None:
        folder = user_recordings_dir()
        try:
            if not getattr(self.desktop, "smoke", False):
                _check_safe_local_dir(folder)
                folder.mkdir(parents=True, exist_ok=True)
                _check_safe_local_dir(folder)
            if folder.is_dir():
                os.startfile(str(folder))
                self.recording_feedback.setText(f"Открыта папка записей: {folder}")
            else:
                self.recording_feedback.setText(f"Папка записей пока не создана: {folder}")
        except OSError:
            self.recording_feedback.setText("Не удалось открыть папку записей в Проводнике.")

    def _on_recording_selected(self, current, previous=None) -> None:
        if current is None:
            self.btn_export_stand.setEnabled(False)
            self.btn_export_as.setEnabled(False)
            return
        filename = str(current.data(Qt.UserRole) or "")
        has_file = bool(filename)
        self.btn_export_stand.setEnabled(has_file)
        self.btn_export_as.setEnabled(has_file)
        if has_file:
            stem = Path(filename).stem
            cur_txt = self.export_name_input.text().strip()
            if not cur_txt or cur_txt == self._last_auto_export_stem:
                self.export_name_input.setText(stem)
                self._last_auto_export_stem = stem

    def refresh_recordings(self) -> None:
        if self.desktop.host.closed:
            self.recordings_list.clear()
            self.recordings_empty_label.show()
            self.btn_export_stand.setEnabled(False)
            self.btn_export_as.setEnabled(False)
            return
        prev_item = self.recordings_list.currentItem()
        prev_name = str(prev_item.data(Qt.UserRole) or "") if prev_item is not None else ""
        profile = self.desktop.host.profile
        try:
            items = recording.recordings(profile)
        except Exception:
            items = []

        self.recordings_list.clear()
        select_row = -1
        for filename in items:
            try:
                info = (profile.path / filename).stat()
                stamp = time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(info.st_mtime))
                mib = info.st_size / 1048576
            except (OSError, ValueError, OverflowError):
                continue
            item = QListWidgetItem(f"{stamp}  ·  {mib:.2f} МиБ  ·  {filename}")
            item.setData(Qt.UserRole, filename)
            self.recordings_list.addItem(item)
            if filename == prev_name:
                select_row = self.recordings_list.count() - 1

        if self.recordings_list.count() == 0:
            self.recordings_empty_label.show()
            self.btn_export_stand.setEnabled(False)
            self.btn_export_as.setEnabled(False)
            if self.export_name_input.text().strip() == self._last_auto_export_stem:
                self.export_name_input.clear()
                self._last_auto_export_stem = ""
        else:
            self.recordings_empty_label.hide()
            self.recordings_list.setCurrentRow(select_row if select_row >= 0 else 0)

    def _selected_recording_for_export(self) -> str | None:
        d = self.desktop
        if d.host.closed:
            self.recording_feedback.setText("Сеанс закрыт — экспорт недоступен.")
            return None
        if d.port.background:
            self.recording_feedback.setText("Дождитесь завершения текущей фоновой операции.")
            return None
        if d.port.recorder.proc or d.starting_capture() or d.port.finalizing:
            self.recording_feedback.setText("Сначала остановите и завершите текущую запись.")
            return None
        cur = self.recordings_list.currentItem()
        if cur is None or not cur.data(Qt.UserRole):
            self.recording_feedback.setText("Выберите завершённую запись из списка.")
            return None
        return str(cur.data(Qt.UserRole))

    def export_to_folder(self) -> None:
        item_name = self._selected_recording_for_export()
        if not item_name:
            return
        profile = self.desktop.host.profile
        suffix = Path(item_name).suffix
        clean_name = self.export_name_input.text().strip() or Path(item_name).stem
        if clean_name.lower().endswith(suffix.lower()):
            clean_name = clean_name[: -len(suffix)].strip()
        if not clean_name or not re.fullmatch(r"[\w -][\w .()-]{0,119}", clean_name) or clean_name.endswith((" ", ".")):
            self.recording_feedback.setText(
                "Проверьте имя копии: используйте буквы, цифры, пробел или дефис без спецсимволов."
            )
            return
        root = profile.path.parent / ("exports-" + profile.path.name)
        dest = root / (clean_name + suffix)
        if os.path.lexists(dest):
            self.recording_feedback.setText(
                f"Файл «{dest.name}» уже существует в папке экспорта. Укажите другое имя."
            )
            return
        self.recording_feedback.setText("Подготавливаю копию записи…")
        self.export_requested.emit(item_name, dest, None)

    def export_save_as(self) -> None:
        item_name = self._selected_recording_for_export()
        if not item_name:
            return
        profile = self.desktop.host.profile
        suffix = Path(item_name).suffix
        chosen_path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить копию записи",
            str(profile.path / item_name),
            f"{suffix[1:].upper()} (*{suffix})",
            options=QFileDialog.DontConfirmOverwrite | QFileDialog.DontResolveSymlinks,
        )
        if not chosen_path:
            return
        dest = Path(chosen_path)
        self.recording_feedback.setText("Подготавливаю сохранение копии…")
        self.export_requested.emit(item_name, dest, dest.parent)

    def set_export_waiting(self, label: str, cancellable: bool) -> None:
        txt = str(label or "").strip()
        self.export_waiting_bar.setVisible(bool(txt))
        if txt:
            self.export_waiting_label.setText(txt)
            self.btn_cancel_export.setVisible(bool(cancellable))
            self.btn_cancel_export.setEnabled(bool(cancellable))

    def on_command_outcome(self, command: str, outcome) -> None:
        """Display in-place feedback for dictation, screenshots, folder open, and export results."""
        if outcome is None:
            return
        msg = str(getattr(outcome, "message", "") or "").strip()
        if msg:
            self.recording_feedback.setText(msg)
        raw = getattr(outcome, "raw", None) or {}
        if getattr(outcome, "kind", "") != "waiting":
            self.set_export_waiting("", False)
        if raw.get("skill") in ("STOP_RECORDING", "EXPORT_RECORDING"):
            self.refresh_recordings()


class Import089Wizard(QFrame):
    """One-click Desktop 0.8.9 import wizard with structured read-only preview and R34 safety guarantees."""

    collapse_requested = Signal()
    import_completed = Signal(str)

    _SETTING_LABELS = {
        "device": "Микрофон",
        "model": "Модель Vosk",
        "voice": "Голос",
        "speed": "Темп, %",
        "gain": "Громкость, %",
        "quality": "Видео",
        "bitrate": "Битрейт",
    }

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self.current_plan = None
        self.current_source: tuple[str, str, Path] | None = None
        self.imported_profile_name: str | None = None
        self._syncing = False

        self.setObjectName("PanelCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)

        head_row = QHBoxLayout()
        cap = QLabel("МАСТЕР ИМПОРТА ДАННЫХ ИЗ 0.8.9", self)
        cap.setObjectName("SectionCap")
        self.source_combo = _WheelSafeComboBox(self)
        self.source_combo.setMinimumWidth(220)
        self.btn_refresh_sources = QPushButton("Обновить", self)
        self.btn_collapse_import = QPushButton("Свернуть мастер", self)
        self.btn_collapse_import.clicked.connect(self.collapse_requested)
        head_row.addWidget(cap)
        head_row.addStretch(1)
        head_row.addWidget(QLabel("Источник:", self))
        head_row.addWidget(self.source_combo)
        head_row.addWidget(self.btn_refresh_sources)
        head_row.addWidget(self.btn_collapse_import)
        lay.addLayout(head_row)

        self.preview_box = QFrame(self)
        self.preview_box.setStyleSheet(
            "QFrame {background-color: #0b141e; border: 1px solid rgba(136, 196, 188, 44); border-radius: 8px;}"
        )
        pl = QVBoxLayout(self.preview_box)
        pl.setContentsMargins(10, 8, 10, 8)
        pl.setSpacing(4)

        self.target_label = QLabel("", self.preview_box)
        self.target_label.setTextFormat(Qt.PlainText)
        self.target_label.setWordWrap(True)
        self.target_label.setStyleSheet("color:#9ef5e6;font-weight:600;font-size:12px;border:none;background:transparent;")

        self.settings_summary_label = QLabel("", self.preview_box)
        self.settings_summary_label.setTextFormat(Qt.PlainText)
        self.settings_summary_label.setWordWrap(True)
        self.settings_summary_label.setStyleSheet("color:#dcebe8;font-size:11.5px;border:none;background:transparent;")

        self.reminders_summary_label = QLabel("", self.preview_box)
        self.reminders_summary_label.setTextFormat(Qt.PlainText)
        self.reminders_summary_label.setWordWrap(True)
        self.reminders_summary_label.setStyleSheet("color:#dcebe8;font-size:11.5px;border:none;background:transparent;")

        self.archive_summary_label = QLabel("", self.preview_box)
        self.archive_summary_label.setTextFormat(Qt.PlainText)
        self.archive_summary_label.setWordWrap(True)
        self.archive_summary_label.setStyleSheet("color:#dcebe8;font-size:11.5px;border:none;background:transparent;")

        pl.addWidget(self.target_label)
        pl.addWidget(self.settings_summary_label)
        pl.addWidget(self.reminders_summary_label)
        pl.addWidget(self.archive_summary_label)
        lay.addWidget(self.preview_box)

        self.r34_badge = QLabel(
            "Исходные файлы 0.8.9 не изменяются (безопасный откат). "
            "Разрешения, .env, логи, веса и трассировки ошибок не переносятся.",
            self,
        )
        self.r34_badge.setTextFormat(Qt.PlainText)
        self.r34_badge.setWordWrap(True)
        self.r34_badge.setStyleSheet(
            "background-color: rgba(38, 184, 160, 20); border: 1px solid rgba(76, 224, 200, 78); "
            "border-radius: 7px; padding: 5px 8px; color: #bfece4; font-size: 11px;"
        )
        lay.addWidget(self.r34_badge)

        act_row = QHBoxLayout()
        self.btn_import = QPushButton("Импортировать из 0.8.9", self)
        self.btn_import.setObjectName("PrimaryBtn")
        self.btn_restart_imported = QPushButton("Перезапустить с импортированным профилем", self)
        self.btn_restart_imported.setObjectName("ApproveBtn")
        self.btn_restart_imported.hide()
        act_row.addWidget(self.btn_import)
        act_row.addWidget(self.btn_restart_imported)
        act_row.addStretch(1)
        lay.addLayout(act_row)

        self.status_label = QLabel("", self)
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color:#8df5e5;font-size:11.5px;")
        self.status_label.hide()
        lay.addWidget(self.status_label)

        self.btn_refresh_sources.clicked.connect(self.refresh_sources)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        self.btn_import.clicked.connect(self.run_import)
        self.btn_restart_imported.clicked.connect(self.restart_into_imported)
        self.refresh_sources()
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _is_already_imported(self, plan) -> bool:
        from skynet.profile import home

        target = home(plan.name)
        if not target.is_dir():
            return False
        try:
            ready_ok = (target / "ready").read_bytes() == b"SV-LAB-1"
            receipt = json.loads((target / "import-089.json").read_text("utf-8"))
            return bool(ready_ok and receipt.get("source") == plan.fingerprint)
        except Exception:
            return False

    def _discover_sources(self) -> list[tuple[str, str, Path]]:
        from skynet import transfer

        assets = self.desktop.port.assets
        outer = getattr(self.desktop, "lab_outer_profile", None)
        if hasattr(transfer, "list_import_sources"):
            try:
                return list(transfer.list_import_sources(assets, outer))
            except Exception:
                pass
        found: list[tuple[str, str, Path]] = []
        if outer is not None:
            outer_p = Path(outer)
            if outer_p.is_dir() and any((outer_p / rel).is_file() for rel in transfer.FILES):
                found.append(("installed", f"Профиль 0.8.9 Lab ({outer_p.name})", outer_p))
        imports_dir = assets.pack.root.parent / "imports"
        if imports_dir.is_dir():
            for child in sorted(imports_dir.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    found.append(("stand", child.name, child))
        return found

    def refresh_sources(self) -> None:
        prev_path = self.current_source[2] if self.current_source is not None else None
        sources = self._discover_sources()
        self._syncing = True
        try:
            self.source_combo.clear()
            for kind, title, folder in sources:
                self.source_combo.addItem(title, (kind, title, Path(folder)))
            if not sources:
                self.source_combo.addItem("Источники 0.8.9 не найдены", None)
                self.source_combo.setEnabled(False)
            else:
                self.source_combo.setEnabled(True)
                pick_idx = 0
                if getattr(self.desktop, "lab_outer_profile", None) is not None:
                    inst_idx = next(
                        (i for i, (k, _t, _p) in enumerate(sources) if k == "installed"),
                        -1,
                    )
                    if inst_idx >= 0:
                        pick_idx = inst_idx
                elif prev_path is not None:
                    same_idx = next(
                        (i for i, (_k, _t, p) in enumerate(sources) if Path(p) == prev_path),
                        -1,
                    )
                    if same_idx >= 0:
                        pick_idx = same_idx
                self.source_combo.setCurrentIndex(pick_idx)
        finally:
            self._syncing = False
        self.refresh_preview()

    def _on_source_changed(self) -> None:
        if self._syncing:
            return
        self._set_status("")
        self.refresh_preview()

    def _compute_preview(self, kind: str, title: str, folder: Path):
        from skynet import transfer

        assets = self.desktop.port.assets
        if hasattr(transfer, "preview_folder"):
            return transfer.preview_folder(folder)
        if kind == "stand":
            return transfer.preview(assets, folder.name)
        files, fingerprint = transfer.contents(folder)
        items, excluded = transfer.reminders(
            files.get("data/reminders.json", {"version": 1, "reminders": []}),
            int(time.time()),
        )
        return transfer.Preview(
            folder,
            fingerprint,
            transfer.preferences(files),
            items,
            excluded,
            files.get(transfer.HISTORY, ()),
        )

    def refresh_preview(self) -> None:
        from skynet import transfer

        data = self.source_combo.currentData()
        self.current_plan = None
        self.current_source = data if isinstance(data, tuple) else None
        if self.current_source is None:
            imports_dir = self.desktop.port.assets.pack.root.parent / "imports"
            self.target_label.setText("Нет доступного профиля или копии 0.8.9 для предпросмотра.")
            self.settings_summary_label.setText(
                f"Поместите копию профиля 0.8.9 в папку {imports_dir} и нажмите «Обновить»."
            )
            self.reminders_summary_label.setText("Напоминания: К переносу: 0 · Исключено: 0")
            self.archive_summary_label.setText("Архив чата Core 0.53: Диалогов: 0 · Сообщений: 0 (доступны в режиме чтения)")
            self.btn_import.setEnabled(False)
            return

        kind, title, folder = self.current_source
        try:
            plan = self._compute_preview(kind, title, folder)
        except Exception as exc:
            self.target_label.setText(f"Источник: {folder}")
            self.settings_summary_label.setText(transfer.failure(exc))
            self.reminders_summary_label.setText("Напоминания: предпросмотр недоступен")
            self.archive_summary_label.setText("Архив чата Core 0.53: предпросмотр недоступен")
            self.btn_import.setEnabled(False)
            return

        self.current_plan = plan
        imported = self._is_already_imported(plan)
        active_now = (not self.desktop.host.closed) and (self.desktop.host.profile.path.name == plan.name)
        state_txt = "Уже импортирован и проверен" if imported else "Новый профиль"
        if active_now:
            state_txt += " (активен сейчас)"
        self.target_label.setText(f"Целевой профиль B: {plan.name}  ·  Статус: {state_txt}")

        if plan.settings:
            parts = []
            for k, v in plan.settings:
                lbl = self._SETTING_LABELS.get(k, k)
                if k == "quality":
                    val_txt = ("720p · 15 FPS", "1080p · 30 FPS")[int(v)]
                elif k == "bitrate":
                    val_txt = f"{int(v) // 1000} kbps"
                elif k == "device":
                    val_txt = str(v) if v else "Системный вход"
                else:
                    val_txt = str(v)
                parts.append(f"{lbl}: {val_txt}")
            self.settings_summary_label.setText(
                f"Настройки к переносу ({len(plan.settings)}): " + "  ·  ".join(parts)
            )
        else:
            self.settings_summary_label.setText("Настройки к переносу (0): нет пользовательских параметров")

        sorted_items = sorted(plan.items, key=lambda r: r[0])
        rem_lines = [f"Напоминания — К переносу: {len(sorted_items)}  ·  Исключено: {len(plan.excluded)}"]
        for due, body in sorted_items[:5]:
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(due))
            rem_lines.append(f"  • {when} · {body}")
        if len(sorted_items) > 5:
            rem_lines.append(f"  … и ещё {len(sorted_items) - 5} напоминаний")
        if plan.excluded:
            reasons: dict[str, int] = {}
            for why, _due, _body in plan.excluded:
                reasons[why] = reasons.get(why, 0) + 1
            reason_summary = ", ".join(f"{k}: {n}" for k, n in reasons.items())
            rem_lines.append(f"  Причины исключения: {reason_summary}")
        self.reminders_summary_label.setText("\n".join(rem_lines))

        dialogs_n = len(plan.archive)
        turns_n = sum(len(d[2]) for d in plan.archive)
        self.archive_summary_label.setText(
            f"Архив чата Core 0.53: Диалогов: {dialogs_n} · Сообщений: {turns_n} (доступны в режиме чтения)"
        )
        has_any = bool(plan.settings or plan.items or plan.archive)
        self.btn_import.setEnabled(has_any)
        if imported and getattr(self.desktop, "lab_outer_profile", None) is not None and not active_now:
            self.imported_profile_name = plan.name
            self.btn_restart_imported.show()

    def _install_plan(self, kind: str, folder: Path, plan) -> tuple[str, bool]:
        from hashlib import sha256
        from skynet import transfer
        from skynet.desk import DEFAULTS
        from skynet.host import Host
        from skynet.language import Understanding
        from skynet.native import Windows
        from skynet.profile import check, home, token

        assets = self.desktop.port.assets
        if hasattr(transfer, "install_folder"):
            return transfer.install_folder(assets, folder, plan)
        if self._is_already_imported(plan):
            return (plan.name, False)
        if kind == "stand" and not os.path.lexists(home(plan.name)):
            return (transfer.install(assets, plan), True)
        check(plan.items or plan.settings or plan.archive, "no_selection")
        target = home(plan.name)
        check(not os.path.lexists(target) and self._compute_preview(kind, "", folder) == plan, "changed")
        expected = dict(DEFAULTS, **dict(plan.settings))
        stage_name = "import-" + token()
        stage = home(stage_name)
        h = Host(stage_name, True, platform=Windows(assets, Understanding(), {}))
        try:
            transfer.write(stage / "settings.json", dict(plan.settings))
            if plan.archive:
                transfer.write(stage / ARCHIVE, plan.archive)
            for due, body in plan.items:
                q = h.draft_import_reminder(due, body)
                check(
                    q.get("code") == "action"
                    and q["preview"]["skill"] == "CREATE_REMINDER"
                    and q["preview"]["target"]["body"] == body
                    and q["preview"]["target"]["deadline"] == due,
                    "consent",
                )
                check(h.confirm(q["nonce"])["status"] == "SUCCEEDED", "create")
            transfer.verify(h, plan, expected)
            receipt = {"source": plan.fingerprint, "count": len(plan.items), "omitted": len(plan.excluded)}
            if plan.archive:
                receipt.update(
                    dialogs=len(plan.archive),
                    turns=sum(len(d[2]) for d in plan.archive),
                    archive=sha256((stage / ARCHIVE).read_bytes()).hexdigest(),
                )
            transfer.write(stage / "import-089.json", receipt)
        finally:
            h.close()
        h2 = Host(stage_name, platform=Windows(assets, Understanding(), {}))
        try:
            transfer.verify(h2, plan, expected)
        finally:
            h2.close()
        proof = transfer.inventory(stage)
        check(self._compute_preview(kind, "", folder) == plan and proof == transfer.inventory(stage), "changed")
        os.rename(stage, target)
        check(transfer.inventory(target) == proof, "published")
        return (plan.name, True)

    def _activate_installed_b_profile(self, outer_profile: Path, profile_name: str) -> None:
        try:
            from skynet import lab_runtime

            lab_runtime.set_active_b_profile(outer_profile, profile_name)
            return
        except ImportError:
            pass
        b_dir = Path(outer_profile) / "desktop-b"
        b_dir.mkdir(parents=True, exist_ok=True)
        ptr = b_dir / "active-profile.json"
        tmp = b_dir / f".active-profile.{os.getpid()}.tmp"
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            json.dump({"profile": profile_name}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, ptr)

    def run_import(self) -> None:
        from skynet import transfer

        busy = _preflight_busy_reason(self.desktop)
        if busy:
            self._set_status(busy)
            return
        if self.current_plan is None or self.current_source is None:
            self._set_status("Выберите доступный источник 0.8.9 и обновите предпросмотр.")
            return
        kind, _title, folder = self.current_source
        plan = self.current_plan
        try:
            profile_name, created = self._install_plan(kind, folder, plan)
        except ValueError as exc:
            if str(exc) == "changed":
                self.refresh_preview()
                self._set_status(
                    "Данные или сроки напоминаний изменились с момента предпросмотра. "
                    "Список обновлён — проверьте его и нажмите «Импортировать из 0.8.9» повторно."
                )
                return
            self._set_status(transfer.failure(exc))
            return
        except Exception as exc:
            self._set_status(transfer.failure(exc))
            return

        self.imported_profile_name = profile_name
        outer = getattr(self.desktop, "lab_outer_profile", None)
        if outer is not None:
            try:
                self._activate_installed_b_profile(Path(outer), profile_name)
            except Exception as exc:
                self._set_status(f"Профиль {profile_name} проверен, но не удалось переключить указатель Lab: {exc}")
                return
            if hasattr(self.desktop, "save_user_prefs"):
                try:
                    self.desktop.save_user_prefs({"imported_089": True})
                except Exception:
                    pass
            self.import_completed.emit(profile_name)
            self.refresh_preview()
            self.btn_restart_imported.show()
            if created:
                self._set_status(
                    f"Профиль {profile_name} создан, проверен и активирован в Lab. "
                    "Нажмите «Перезапустить с импортированным профилем» для перехода."
                )
            else:
                self._set_status(
                    f"Профиль {profile_name} уже импортирован и проверен (повтор без перезаписи) и назначен активным."
                )
        else:
            if hasattr(self.desktop, "save_user_prefs"):
                try:
                    self.desktop.save_user_prefs({"imported_089": True})
                except Exception:
                    pass
            self.import_completed.emit(profile_name)
            self.refresh_preview()
            if created:
                self._set_status(
                    f"Профиль {profile_name} создан и проверен. Для запуска на стенде: sv.py start --profile {profile_name}"
                )
            else:
                self._set_status(
                    f"Профиль {profile_name} уже импортирован и проверен (идемпотентный повтор без изменений)."
                )

    def restart_into_imported(self) -> None:
        busy = _preflight_busy_reason(self.desktop)
        if busy:
            self._set_status(busy)
            return
        self.desktop.restart = True
        self.desktop.exit()


class _SpeakerRecordBridge(QObject):
    progress = Signal(int, int)  # (run_id, pct 0..100)
    finished = Signal(int, object, str)  # (run_id, emb_tuple_or_None, err_text)


class SettingsPage(QWidget):
    """Real Desktop settings page organized into 4 UI 2.0 cards with atomic R39 save and collapsible 0.8.9 wizard."""

    switch_to_classic_requested = Signal()
    compact_mode_changed = Signal(str)
    open_updates_requested = Signal()
    global_hotkey_changed = Signal(bool)

    _SPEAKER_WIZARD_PHRASES: tuple[str, ...] = (
        "Скайнет, какая сейчас погода и сколько времени?",
        "Скайнет, поставь таймер на пять минут и включи музыку.",
        "Скайнет, открой мои напоминания на сегодня.",
    )

    def __init__(self, desktop, parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._syncing = False
        self._controls: dict[str, QWidget] = {}
        self._sliders: dict[str, _WheelSafeSlider] = {}
        self._control_labels: dict[str, str] = {}
        self._import_manually_expanded = False
        self._import_manually_collapsed = False
        self._recycle_toggled_off = False
        self._speaker_syncing = False
        self._speaker_wizard_mode = ""  # "" | "enroll" | "append"
        self._speaker_append_profile_id = ""
        self._speaker_collected_embs: list[tuple[float, ...]] = []
        self._speaker_record_run_id = 0
        self._speaker_record_cancel: threading.Event | None = None
        self._speaker_recording_busy = False
        self._speaker_was_standby = False
        self._speaker_pcm_injector = None
        self._speaker_injector_calls = 0
        self._speaker_bridge = _SpeakerRecordBridge(self)
        self._speaker_bridge.progress.connect(self._on_speaker_capture_progress)
        self._speaker_bridge.finished.connect(self._on_speaker_capture_finished)
        self.speaker_profile_cards: list[QFrame] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top_wrap = QWidget(self)
        top_lay = QVBoxLayout(top_wrap)
        top_lay.setContentsMargins(16, 12, 16, 8)
        top_lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("Настройки", top_wrap)
        title.setObjectName("PageTitle")
        self.dirty_badge = QLabel("Есть неприменённые изменения", top_wrap)
        self.dirty_badge.setStyleSheet(
            "background:#3a2b10;color:#ffd88c;border:1px solid #8a6420;border-radius:10px;padding:2px 9px;font-size:11px;"
        )
        self.dirty_badge.hide()
        self.btn_open_updates = QPushButton("Обновления и откат версии →", top_wrap)
        self.btn_open_updates.setToolTip("Перейти к управлению обновлениями и откатом канала Lab")
        self.btn_open_updates.clicked.connect(self.open_updates_requested)
        self.btn_classic = QPushButton("Переключиться в прежний интерфейс", top_wrap)
        self.btn_classic.setToolTip(
            "Переключает окно на текущий сеанс без сохранения настроек и прав записи. "
            "Режим при запуске сохраняется кнопкой «Сохранить»."
        )
        self.btn_classic.clicked.connect(self.switch_to_classic_requested)
        self.btn_classic.hide()
        head.addWidget(title, 1)
        head.addWidget(self.dirty_badge)
        head.addWidget(self.btn_open_updates)
        head.addWidget(self.btn_classic)
        top_lay.addLayout(head)

        scroll = QScrollArea(top_wrap)
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll_body = QWidget(scroll)
        scroll_body.setMinimumWidth(0)
        scroll_body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        scroll_lay = QVBoxLayout(scroll_body)
        scroll_lay.setContentsMargins(0, 0, 4, 4)
        scroll_lay.setSpacing(10)

        def _make_section_card(caption_text: str) -> tuple[QFrame, QVBoxLayout, QFormLayout]:
            card, card_lay = _card(scroll_body, spacing=8)
            card.setMinimumWidth(0)
            cap = QLabel(caption_text, card)
            cap.setObjectName("SectionCap")
            cap.setWordWrap(True)
            cap.setMinimumWidth(0)
            card_lay.addWidget(cap)
            form_host = QWidget(card)
            form_host.setMinimumWidth(0)
            form = QFormLayout(form_host)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
            form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
            form.setContentsMargins(2, 2, 2, 2)
            form.setSpacing(8)
            card_lay.addWidget(form_host)
            scroll_lay.addWidget(card)
            return card, card_lay, form

        def add_combo(
            parent_card: QFrame,
            form: QFormLayout,
            key: str,
            pairs: list[tuple[str, object]],
            label_text: str,
        ) -> QComboBox:
            cb = _WheelSafeComboBox(parent_card)
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(12)
            cb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            cb.setMinimumWidth(0)
            cb.setMaximumWidth(480)
            for caption, val in pairs:
                cb.addItem(caption, val)
            cb.currentIndexChanged.connect(self._mark_dirty)
            self._controls[key] = cb
            self._control_labels[key] = label_text
            form.addRow(label_text, cb)
            return cb

        def add_spin(
            parent_card: QFrame,
            form: QFormLayout,
            key: str,
            label_text: str,
            lo: int,
            hi: int,
        ) -> QSpinBox:
            spin = _WheelSafeSpinBox(parent_card)
            spin.setRange(lo, hi)
            spin.valueChanged.connect(self._mark_dirty)
            self._controls[key] = spin
            self._control_labels[key] = label_text
            form.addRow(label_text, spin)
            return spin

        def add_slider_spin(
            parent_card: QFrame,
            form: QFormLayout,
            key: str,
            label_text: str,
            lo: int,
            hi: int,
            *,
            suffix: str = " %",
        ) -> QSpinBox:
            row_w = QWidget(parent_card)
            row_lay = QHBoxLayout(row_w)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(10)
            slider = _WheelSafeSlider(Qt.Horizontal, row_w)
            slider.setRange(lo, hi)
            slider.setMinimumWidth(140)
            slider.setMaximumWidth(280)
            spin = _WheelSafeSpinBox(row_w)
            spin.setRange(lo, hi)
            spin.setSuffix(suffix)
            spin.setMinimumWidth(64)
            spin.setMaximumWidth(82)
            spin.setFixedWidth(74)

            def _on_slider(val: int, sp_ref=spin) -> None:
                if sp_ref.value() != val:
                    sp_ref.blockSignals(True)
                    try:
                        sp_ref.setValue(val)
                    finally:
                        sp_ref.blockSignals(False)
                self._mark_dirty()

            def _on_spin(val: int, sl_ref=slider) -> None:
                if sl_ref.value() != val:
                    sl_ref.blockSignals(True)
                    try:
                        sl_ref.setValue(val)
                    finally:
                        sl_ref.blockSignals(False)
                self._mark_dirty()

            slider.valueChanged.connect(_on_slider)
            spin.valueChanged.connect(_on_spin)
            row_lay.addWidget(slider, 1)
            row_lay.addWidget(spin)
            row_lay.addStretch(1)
            self._controls[key] = spin
            self._sliders[key] = slider
            self._control_labels[key] = label_text
            form.addRow(label_text, row_w)
            return spin

        def add_check(parent_card: QFrame, form: QFormLayout, key: str, text: str) -> QCheckBox:
            chk = _ThemedCheckBox(text, parent_card)
            chk.toggled.connect(self._mark_dirty)
            self._controls[key] = chk
            self._control_labels[key] = text
            form.addRow(chk)
            return chk

        # Card 1: Голос и озвучивание
        c1_card, _c1_lay, form_voice = _make_section_card("ГОЛОС И ОЗВУЧИВАНИЕ")
        voice_cb = add_combo(
            c1_card,
            form_voice,
            "voice",
            [
                ("Скайнет · Локальный нейро-голос (офлайн)", "edge"),
                ("Светлана · Облачный голос Edge", "svetlana_edge"),
                ("Ирина · Windows", "irina"),
                ("Павел · Windows", "pavel"),
            ],
            "Озвучивание",
        )
        voice_cb.currentIndexChanged.connect(self._sync_voice_acoustics_enabled)
        add_combo(
            c1_card,
            form_voice,
            "voice_acoustics",
            [
                ("Зал Мейнфрейма (по умолчанию)", "mainframe_hall"),
                ("Студийный бархат", "dry_cinema"),
            ],
            "Акустика голоса",
        )
        add_combo(
            c1_card,
            form_voice,
            "reply_pace",
            [
                ("Авто (кратко в играх)", "auto"),
                ("Естественный диалог", "conversational"),
                ("Всегда краткий", "gaming"),
            ],
            "Темп ответов",
        )
        voice_reg_cb = add_combo(
            c1_card,
            form_voice,
            "voice_register",
            [
                ("Авто · Дневной / Игровой / Ночной 23:00–07:00", "auto"),
                ("Дневной · Живой естественный", "day"),
                ("Игровой · Предельно лаконичный", "gaming"),
                ("Ночной · Тихий камерный (23:00–07:00)", "night"),
            ],
            "Регистр подачи голоса",
        )
        self._apply_voice_register_lock_ui(voice_reg_cb)
        spoken_cb = add_combo(
            c1_card,
            form_voice,
            "spoken_mode",
            [
                ("Всегда (текст и голос)", "always"),
                ("Только на голос и уведомления", "voice_only"),
                ("Выключено", "off"),
            ],
            "Режим озвучивания",
        )
        spoken_cb.currentIndexChanged.connect(self._on_spoken_mode_changed)
        add_combo(
            c1_card,
            form_voice,
            "music_target",
            [
                ("Яндекс Музыка (по умолчанию)", "yandex_music"),
                ("Любой аудиоплеер (кроме браузера)", "non_browser"),
            ],
            "Плеер для музыки",
        )
        add_slider_spin(c1_card, form_voice, "gain", "Громкость речи, %", 0, 100, suffix=" %")
        add_slider_spin(c1_card, form_voice, "speed", "Темп, %", 70, 150, suffix=" %")

        self.microphones = _WheelSafeComboBox(c1_card)
        self.microphones.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.microphones.setMinimumContentsLength(12)
        self.microphones.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.microphones.setMinimumWidth(0)
        self.microphones.setMaximumWidth(480)
        self.microphones.currentIndexChanged.connect(self._mark_dirty)
        self._controls["device"] = self.microphones
        self._control_labels["device"] = "Микрофон"
        mic_row = QHBoxLayout()
        mic_row.setSpacing(8)
        mic_row.addWidget(self.microphones, 1)
        btn_enum_in = QPushButton("Перечислить входы", c1_card)
        btn_enum_in.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        btn_enum_in.clicked.connect(self.enumerate_inputs)
        mic_row.addWidget(btn_enum_in)
        mic_row.addStretch(1)
        form_voice.addRow("Микрофон", mic_row)

        stt_cb = add_combo(
            c1_card,
            form_voice,
            "stt_engine",
            [
                ("Авто · Whisper Turbo GPU + Parakeet CPU (Zero-Vosk, RU+EN)", "auto_hybrid"),
                ("Whisper Turbo · Макс. точность RU+EN (Zero-Vosk, парковка 0 МБ)", "whisper_gpu"),
                ("Parakeet V3 · Быстрый CPU INT8 (Zero-Vosk, 0 МБ VRAM всегда)", "parakeet_cpu"),
                ("Базовый лёгкий · Только встроенный Vosk", "vosk_only"),
            ],
            "Распознавание речи (STT)",
        )
        stt_cb.setToolTip(
            "В режимах Авто / Whisper Turbo / Parakeet V3 работает контур Zero-Vosk (без загрузки Vosk в ОЗУ). "
            "Режим «Только встроенный Vosk» остаётся резервным."
        )
        stt_cb.currentIndexChanged.connect(self._sync_vosk_legacy_rows_visibility)
        llm_cb = add_combo(
            c1_card,
            form_voice,
            "llm_mode",
            [
                ("Авто · Qwen3-8B GPU + Qwen3-1.7B CPU в играх (офлайн)", "auto_hybrid"),
                ("Эксперты · Qwen3.6-35B-A3B MoE + 1.7B в играх (офлайн)", "moe_35b"),
                ("Qwen3-8B · Полный контур GPU (парковка 0 МБ VRAM)", "gpu_8b"),
                ("Qwen3-1.7B · Лёгкий эко-контур CPU (0 МБ VRAM всегда)", "cpu_eco"),
                ("Выключено · Только быстрые команды и Core 0.53", "off"),
            ],
            "Интеллект Ядра (LLM)",
        )
        llm_cb.setToolTip(
            "Локальный движок Cognitive Core v2 для живого диалога и самодиагностики. "
            "Все быстрые команды Windows работают в контуре Системы 1 (< 5 мс) даже при выключенной LLM."
        )
        llm_ctx_cb = add_combo(
            c1_card,
            form_voice,
            "llm_ctx_size",
            [
                ("4 096 токенов · Быстрый отклик и минимум памяти (по умолчанию)", 4096),
                ("16 384 токена · Расширенный диалог и код (~+1 ГБ памяти)", 16384),
                ("32 768 токенов · Максимальный контекст (до 80 стр. текста)", 32768),
            ],
            "Контекстное окно диалога",
        )
        llm_ctx_cb.setToolTip(
            "Размер контекстного окна диалога для Qwen3-8B и Qwen3.6-35B-A3B MoE "
            "(для лёгкого эко-контура 1.7B CPU безопасно ограничивается до 8 192 токенов)."
        )

        # Multi-User Trusted Timbre Verification Panel («Доверенные голоса (Speaker ID)») inside Card 1
        self.speaker_passport_panel = self._build_speaker_passport_panel(c1_card)
        _c1_lay.addWidget(self.speaker_passport_panel)

        form_tail_host = QWidget(c1_card)
        form_tail_host.setMinimumWidth(0)
        form_voice_tail = QFormLayout(form_tail_host)
        form_voice_tail.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form_voice_tail.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        form_voice_tail.setContentsMargins(2, 2, 2, 2)
        form_voice_tail.setSpacing(8)
        _c1_lay.addWidget(form_tail_host)

        add_combo(
            c1_card,
            form_voice_tail,
            "gpu_idle_park_sec",
            [
                ("Через 30 сек простоя (макс. экономия памяти)", 30),
                ("Через 1 минуту простоя", 60),
                ("Через 5 минут простоя", 300),
                ("Через 10 минут простоя", 600),
                ("Через 20 минут простоя (по умолчанию)", 1200),
                ("Держать в памяти (выгружать только в играх)", 0),
            ],
            "Автовыгрузка ИИ из видеопамяти (VRAM)",
        )
        add_check(
            c1_card,
            form_voice_tail,
            "live_streaming_dictation",
            "Живая печать диктовки на лету (с автоправкой пунктуации)",
        )
        add_check(
            c1_card,
            form_voice_tail,
            "dialogue_followup_window",
            "Окно живой беседы (8 с после ответа без «Скайнет»)",
        )

        add_slider_spin(c1_card, form_voice_tail, "seconds", "Одиночный ввод и ответ, с", 2, 9, suffix=" с")
        add_check(c1_card, form_voice_tail, "wake", "Ожидать «Скайнет» в начале голосовой команды")
        add_check(c1_card, form_voice_tail, "finish_phrase", "При звуке продлевать одиночный ввод и ответ до 9 с")
        add_check(c1_card, form_voice_tail, "interrupt", "В дежурном режиме слушать «Скайнет, замолчи» даже при озвучивании")
        add_check(
            c1_card,
            form_voice_tail,
            "audio_ducking",
            "Приглушать другие приложения во время слушания и речи",
        )
        add_check(
            c1_card,
            form_voice_tail,
            "command_window",
            "Окно команд: слушать следующие команды без повтора «Скайнет»",
        )
        add_slider_spin(
            c1_card,
            form_voice_tail,
            "command_window_sec",
            "Таймаут тишины окна команд, с",
            4,
            20,
            suffix=" с",
        )

        spoken_chk = _ThemedCheckBox("Озвучивать ответы", c1_card)
        spoken_chk.hide()
        spoken_chk.toggled.connect(self._on_spoken_checkbox_toggled)
        self._controls["spoken"] = spoken_chk

        # Card 2: Интерфейс и компактная сфера
        c2_card, _c2_lay, form_ui = _make_section_card("ИНТЕРФЕЙС И КОМПАКТНАЯ СФЕРА")
        ui_mode_cb = add_combo(
            c2_card,
            form_ui,
            "ui_mode",
            [("Новый интерфейс (3.2)", "modern"), ("Прежний интерфейс", "classic")],
            "Интерфейс при запуске",
        )
        form_ui.setRowVisible(ui_mode_cb, False)
        add_combo(
            c2_card,
            form_ui,
            "compact_mode",
            [("Режим Б · тихий (по умолчанию)", "B"), ("Режим А · автораскрытие", "A")],
            "Компактный спутник",
        )
        orb_cb = add_combo(
            c2_card,
            form_ui,
            "orb_style",
            [
                ("Мейнфрейм Salvation · Изумруд + Рубин (по умолчанию)", "salvation_ruby"),
                ("Синаптический Мейнфрейм · Чистый Изумруд", "synaptic_emerald"),
                ("Живая дымка · Классика UI 3.0", "classic_mist"),
            ],
            "Стиль 3D-Ядра",
        )
        orb_cb.currentIndexChanged.connect(self._on_orb_style_preview_changed)
        orb_wave_chk = add_check(
            c2_card,
            form_ui,
            "orb_voice_wave",
            "Голосовая волна поверх 3D-Ядра при речи",
        )
        orb_wave_chk.toggled.connect(self._on_orb_voice_wave_preview_changed)
        add_check(c2_card, form_ui, "tray", "Сворачивать в трей при закрытии")
        add_check(
            c2_card,
            form_ui,
            "global_hotkey",
            "Глобальная клавиша Ctrl+Shift+Space для голосового ввода",
        )
        add_check(
            c2_card,
            form_ui,
            "stage_neural_bg",
            "Фоновые нейронные пути Мейнфрейма на Сцене Ядра",
        )
        add_check(
            c2_card,
            form_ui,
            "show_stage_hud",
            "Показывать HUD-телеметрию ПК и Скайнета на Сцене Ядра",
        )
        add_check(
            c2_card,
            form_ui,
            "eco_battery_mode",
            "Эко-режим на батарее ноутбука (30 FPS Сферы и выгрузка ИИ за 15 с)",
        )

        # Card 3: Сеть, звук и системные разрешения
        c3_card, _c3_lay, form_sys = _make_section_card("СЕТЬ, ЗВУК И СИСТЕМНЫЕ РАЗРЕШЕНИЯ")
        add_slider_spin(c3_card, form_sys, "volume_step", "Шаг громкости Windows, %", 1, 100, suffix=" %")
        for key, label_text in zip(audio_output.OPTIONS, ("Наушники", "Колонки")):
            cb = _WheelSafeComboBox(c3_card)
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(12)
            cb.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            cb.setMinimumWidth(0)
            cb.setMaximumWidth(480)
            cb.currentIndexChanged.connect(self._mark_dirty)
            self._controls[key] = cb
            self._control_labels[key] = label_text
            form_sys.addRow(label_text, cb)

        self.outputs_note = QLabel("", c3_card)
        self.outputs_note.setObjectName("MutedNote")
        self.outputs_note.setWordWrap(True)
        out_btn = QPushButton("Обновить выходы", c3_card)
        out_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        out_btn.clicked.connect(lambda _c=False: self.enumerate_outputs())
        form_sys.addRow(self.outputs_note)
        form_sys.addRow(out_btn)

        add_check(c3_card, form_sys, "include_calls", "Переключать также выход связи до конца сеанса")

        city_edit = QLineEdit(c3_card)
        city_edit.textChanged.connect(self._mark_dirty)
        self._controls["city"] = city_edit
        self._control_labels["city"] = "Город для погоды"
        form_sys.addRow("Город для погоды", city_edit)

        self.sites_edit = QLineEdit(c3_card)
        self.sites_edit.setPlaceholderText("Например: example.com docs.example.com")
        self.sites_edit.textChanged.connect(self._mark_dirty)
        self._control_labels["sites_edit"] = "Дополнительные сайты"
        form_sys.addRow("Дополнительные сайты", self.sites_edit)

        add_check(c3_card, form_sys, "network", "Разрешить веб и погоду")
        add_check(c3_card, form_sys, "system", "Разрешить блокировку компьютера")
        recycle_chk = add_check(c3_card, form_sys, "recycle", "Разрешить просмотр состава и очистку корзины на сеанс")
        recycle_chk.toggled.connect(self._on_recycle_toggled)
        recycle_note = QLabel(
            "Разрешение для корзины действует только до выхода из помощника ради безопасности.",
            c3_card,
        )
        recycle_note.setObjectName("MutedNote")
        recycle_note.setWordWrap(True)
        form_sys.addRow(recycle_note)

        # Card 4: Переход с версии 0.8.9 и модели речи
        c4_card, c4_lay, form_mig = _make_section_card("ПЕРЕХОД С ВЕРСИИ 0.8.9 И МОДЕЛИ РЕЧИ")
        self._c4_card = c4_card
        self._form_mig = form_mig
        self.zero_vosk_archive_note = QLabel(
            "Контур Zero-Vosk активен: архивные модели Vosk отключены и не занимают память (0 МБ).",
            c4_card,
        )
        self.zero_vosk_archive_note.setObjectName("MutedNote")
        self.zero_vosk_archive_note.setWordWrap(True)
        self.zero_vosk_archive_note.setTextFormat(Qt.PlainText)
        form_mig.addRow(self.zero_vosk_archive_note)
        add_combo(c4_card, form_mig, "model", [("Малая", "small"), ("Большая · при наличии", "large")], "Модель Vosk")
        self.pack_view = PackView(self.desktop.port.assets.pack)
        form_mig.addRow("Пакет речи", self.pack_view)

        self.import_collapsed_bar = QFrame(c4_card)
        self.import_collapsed_bar.setStyleSheet(
            "QFrame {background-color: rgba(38, 184, 160, 20); border: 1px solid rgba(76, 224, 200, 78); border-radius: 8px;}"
        )
        ic_lay = QHBoxLayout(self.import_collapsed_bar)
        ic_lay.setContentsMargins(10, 7, 10, 7)
        ic_lay.setSpacing(8)
        self.import_collapsed_label = QLabel("✓ Данные из 0.8.9 перенесены", self.import_collapsed_bar)
        self.import_collapsed_label.setTextFormat(Qt.PlainText)
        self.import_collapsed_label.setStyleSheet("color:#bfece4;font-size:12px;font-weight:600;border:none;background:transparent;")
        self.btn_expand_import = QPushButton("Открыть мастер импорта", self.import_collapsed_bar)
        self.btn_expand_import.clicked.connect(self._expand_import_wizard)
        ic_lay.addWidget(self.import_collapsed_label, 1)
        ic_lay.addWidget(self.btn_expand_import)
        self.import_collapsed_bar.hide()
        c4_lay.addWidget(self.import_collapsed_bar)

        self.import_wizard = Import089Wizard(self.desktop, c4_card)
        self.import_wizard.collapse_requested.connect(self._collapse_import_wizard)
        self.import_wizard.import_completed.connect(self._on_import_completed)
        c4_lay.addWidget(self.import_wizard)

        scroll_lay.addStretch(1)
        scroll.setWidget(scroll_body)
        top_lay.addWidget(scroll, 1)
        root.addWidget(top_wrap, 1)

        self.save_bar = QFrame(self)
        self.save_bar.setObjectName("SettingsSaveBar")
        sb_lay = QVBoxLayout(self.save_bar)
        sb_lay.setContentsMargins(16, 8, 16, 10)
        sb_lay.setSpacing(6)

        self.settings_feedback = QLabel("", self.save_bar)
        self.settings_feedback.setTextFormat(Qt.PlainText)
        self.settings_feedback.setWordWrap(True)
        self.settings_feedback.setStyleSheet("color:#8df5e5;font-size:12px;")
        self.settings_feedback.hide()
        sb_lay.addWidget(self.settings_feedback)

        bottom = QHBoxLayout()
        self.btn_preview_voice = QPushButton("Проверить голос", self.save_bar)
        self.btn_reset_changes = QPushButton("Сбросить изменения", self.save_bar)
        self.btn_reset_changes.setEnabled(False)
        self.btn_save = QPushButton("Сохранить", self.save_bar)
        self.btn_save.setObjectName("PrimaryBtn")
        bottom.addWidget(self.btn_preview_voice)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_reset_changes)
        bottom.addWidget(self.btn_save)
        sb_lay.addLayout(bottom)
        root.addWidget(self.save_bar)

        self.btn_preview_voice.clicked.connect(self._preview_voice)
        self.btn_reset_changes.clicked.connect(self.reset_unsaved_changes)
        self.btn_save.clicked.connect(self.save_settings)
        self.enumerate_inputs()
        self.enumerate_outputs()
        self.sync_from_options()
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def _is_089_imported(self) -> bool:
        if bool(self.desktop.options.get("imported_089", False)):
            return True
        if not self.desktop.host.closed:
            try:
                return (self.desktop.host.profile.path / "import-089.json").is_file()
            except OSError:
                return False
        return False

    def _collapse_import_wizard(self) -> None:
        self._import_manually_expanded = False
        self._import_manually_collapsed = True
        self._sync_c4_card_visibility()

    def _sync_c4_card_visibility(self) -> None:
        stt_cb = self._controls.get("stt_engine")
        model_w = self._controls.get("model")
        form_mig = getattr(self, "_form_mig", None)
        c4_card = getattr(self, "_c4_card", None)
        if not isinstance(stt_cb, QComboBox) or model_w is None or form_mig is None:
            return
        stt_mode = str(stt_cb.currentData() or "auto_hybrid").strip().lower()
        show_vosk = stt_mode == "vosk_only"
        imported = self._is_089_imported()
        has_plan = getattr(self.import_wizard, "current_plan", None) is not None
        has_pending_unimported_089 = (not imported) and has_plan

        form_mig.setRowVisible(model_w, show_vosk)
        form_mig.setRowVisible(self.pack_view, show_vosk)
        form_mig.setRowVisible(self.zero_vosk_archive_note, not show_vosk)

        if self._import_manually_expanded:
            self.import_collapsed_bar.hide()
            self.import_wizard.show()
        elif imported:
            self.import_collapsed_label.setText("✓ Данные из 0.8.9 перенесены")
            self.import_collapsed_bar.show()
            self.import_wizard.hide()
        elif has_plan and not self._import_manually_collapsed:
            self.import_collapsed_bar.hide()
            self.import_wizard.show()
        elif has_plan and self._import_manually_collapsed:
            self.import_collapsed_label.setText("Мастер импорта данных из 0.8.9 свёрнут")
            self.import_collapsed_bar.show()
            self.import_wizard.hide()
        else:
            self.import_collapsed_label.setText("Архивных профилей версии 0.8.9 не обнаружено")
            self.import_collapsed_bar.show()
            self.import_wizard.hide()

        if c4_card is not None:
            if not show_vosk and not self._import_manually_expanded:
                c4_card.hide()
            else:
                c4_card.show()

    def _sync_vosk_legacy_rows_visibility(self) -> None:
        self._sync_c4_card_visibility()

    def _sync_import_wizard_visibility(self) -> None:
        self._sync_c4_card_visibility()

    def _expand_import_wizard(self) -> None:
        self._import_manually_expanded = True
        self._import_manually_collapsed = False
        self.import_wizard.refresh_sources()
        self._sync_c4_card_visibility()

    def _on_import_completed(self, _profile_name: str) -> None:
        # Keep the wizard visible during the current session so restart button remains accessible.
        self._import_manually_expanded = True
        self._import_manually_collapsed = False
        self._sync_c4_card_visibility()

    def enumerate_inputs(self) -> None:
        self._syncing = True
        try:
            self.microphones.clear()
            self.microphones.addItem("Системный вход", "")
            try:
                for index, name in input_devices():
                    self.microphones.addItem(f"{index} · {name}", name)
            except Exception:
                self.show_feedback("Не удалось получить список микрофонов.")
            val = self.desktop.options.get("device", "")
            idx = self.microphones.findData(val)
            if idx == -1:
                self.microphones.addItem("Недоступен · " + val, val)
                idx = self.microphones.count() - 1
            self.microphones.setCurrentIndex(idx)
        finally:
            self._syncing = False

    def enumerate_outputs(self, *, use_saved: bool = False) -> None:
        self._syncing = True
        try:
            try:
                view = audio_output.snapshot()
                self.outputs_note.setText("\n".join(f"{role} · {value}" for role, value in view.describe().items()))
            except Exception:
                view = None
                self.outputs_note.setText("Не удалось прочитать назначения аудиовыходов Windows.")
            for key in audio_output.OPTIONS:
                box: QComboBox = self._controls[key]  # type: ignore[assignment]
                selected = (
                    self.desktop.options.get(key, "")
                    if use_saved or not box.count()
                    else box.currentData()
                )
                box.clear()
                box.addItem("Не выбрано", "")
                if view:
                    for dev in view.active:
                        box.addItem(dev.label(), dev.id)
                idx = box.findData(selected)
                if idx < 0:
                    box.addItem("Недоступен · выберите выход заново", selected)
                    idx = box.count() - 1
                box.setCurrentIndex(idx)
        finally:
            self._syncing = False

    def _saved_spoken_mode(self) -> str:
        opts = self.desktop.options
        if hasattr(self.desktop, "get_spoken_mode"):
            spoken_mode = str(self.desktop.get_spoken_mode())
        else:
            raw_mode = opts.get("spoken_mode")
            if raw_mode in ("always", "voice_only", "off"):
                spoken_mode = raw_mode
                if opts.get("spoken") is False:
                    spoken_mode = "off"
                elif opts.get("spoken") is True and spoken_mode == "off":
                    spoken_mode = "always"
            else:
                spoken_mode = "always" if opts.get("spoken") else "off"
        if spoken_mode not in ("always", "voice_only", "off"):
            spoken_mode = "always" if opts.get("spoken") else "off"
        return spoken_mode

    def _saved_voice_prefs(self) -> dict[str, object]:
        from skynet.nlu.tts_local_v2 import load_voice_prefs

        prof_path = None if self.desktop.host.closed else self.desktop.host.profile.path
        return load_voice_prefs(prof_path)

    @staticmethod
    def _saved_ui_voice(opts: dict, saved_vp: dict[str, str]) -> str:
        raw_v = str(opts.get("voice", "edge") or "edge")
        if raw_v == "ruslan":
            return "edge"
        if raw_v == "edge":
            return "svetlana_edge" if saved_vp.get("engine") == "svetlana_cloud" else "edge"
        return raw_v

    def _apply_voice_register_lock_ui(self, reg_cb: QComboBox | None = None) -> None:
        from skynet.nlu.tts_local_v2 import (
            EXPERIMENTAL_VOICE_REGISTER_LOCKED,
            VOICE_REGISTER_LOCKED_TOOLTIP_RU,
        )

        cb = reg_cb if isinstance(reg_cb, QComboBox) else self._controls.get("voice_register")
        if not isinstance(cb, QComboBox):
            return
        if EXPERIMENTAL_VOICE_REGISTER_LOCKED:
            cb.setEnabled(False)
            cb.setToolTip(VOICE_REGISTER_LOCKED_TOOLTIP_RU)
        else:
            cb.setEnabled(True)
            cb.setToolTip("Контекстный регистр подачи голоса (Дневной / Игровой / Ночной 23:00–07:00).")

    def _sync_voice_acoustics_enabled(self) -> None:
        voice_cb = self._controls.get("voice")
        ac_cb = self._controls.get("voice_acoustics")
        if not isinstance(voice_cb, QComboBox) or not isinstance(ac_cb, QComboBox):
            return
        is_skynet_local = voice_cb.currentData() == "edge"
        ac_cb.setEnabled(is_skynet_local)
        if is_skynet_local:
            ac_cb.setToolTip("Акустический профиль локального нейро-голоса Скайнет.")
        else:
            ac_cb.setToolTip("Доступно только для локального нейро-голоса Скайнет.")

    def _unsaved_field_labels(self) -> list[str]:
        opts = self.desktop.options
        saved_spoken = self._saved_spoken_mode()
        saved_vp = self._saved_voice_prefs()
        changed: list[str] = []
        for key, w in self._controls.items():
            if key == "spoken":
                continue
            if key == "voice":
                saved = self._saved_ui_voice(opts, saved_vp)
            elif key == "voice_acoustics":
                saved = saved_vp["acoustics"]
            elif key == "reply_pace":
                saved = saved_vp["reply_pace"]
            elif key == "voice_register":
                saved = str(saved_vp.get("voice_register") or "auto")
            elif key == "stt_engine":
                saved = saved_vp["stt_engine"]
            elif key == "llm_mode":
                saved = str(saved_vp.get("llm_mode") or "auto_hybrid")
            elif key == "llm_ctx_size":
                saved = int(saved_vp.get("llm_ctx_size", 4096) or 4096)
            elif key == "gpu_idle_park_sec":
                saved = saved_vp.get("gpu_idle_park_sec", 1200)
            elif key == "live_streaming_dictation":
                saved = bool(saved_vp.get("live_streaming_dictation", True))
            elif key == "dialogue_followup_window":
                saved = bool(saved_vp.get("dialogue_followup_window", True))
            elif key == "orb_style":
                saved = str(saved_vp.get("orb_style") or "salvation_ruby")
            elif key == "orb_voice_wave":
                saved = bool(saved_vp.get("orb_voice_wave", True))
            elif key == "stage_neural_bg":
                saved = bool(saved_vp.get("stage_neural_bg", True))
            elif key == "spoken_mode":
                saved = saved_spoken
            elif key == "global_hotkey":
                saved = bool(opts.get("global_hotkey", True))
            elif key == "show_stage_hud":
                from skynet.nlu.tts_local_v2 import voice_prefs_path

                prof_p = None if self.desktop.host.closed else self.desktop.host.profile.path
                has_vp = bool(prof_p is not None and voice_prefs_path(prof_p).is_file())
                saved = bool(saved_vp.get("show_stage_hud", True)) if has_vp else bool(opts.get("show_stage_hud", True))
            elif key == "eco_battery_mode":
                saved = bool(saved_vp.get("eco_battery_mode", True))
            elif key == "audio_ducking":
                saved = bool(opts.get("audio_ducking", True))
            elif key == "command_window":
                saved = bool(opts.get("command_window", True))
            elif key == "command_window_sec":
                saved = int(opts.get("command_window_sec", 8))
            elif key == "music_target":
                saved = opts.get("music_target", "yandex_music")
            elif key in ("device", "headphones", "speakers", "city"):
                saved = opts.get(key, "")
            else:
                saved = opts.get(key)
            is_diff = False
            if isinstance(w, QCheckBox):
                is_diff = bool(w.isChecked()) != bool(saved)
            elif isinstance(w, QSpinBox):
                is_diff = saved is not None and int(w.value()) != int(saved)
            elif isinstance(w, QComboBox):
                is_diff = w.currentData() != saved
            elif isinstance(w, QLineEdit):
                is_diff = w.text().strip() != str(saved or "").strip()
            if is_diff:
                changed.append(self._control_labels.get(key, key))
        saved_sites = " ".join(sorted(self.desktop.port.sites))
        current_sites = " ".join(self.sites_edit.text().split())
        if current_sites != saved_sites:
            changed.append(self._control_labels.get("sites_edit", "Дополнительные сайты"))
        return changed

    def _clear_dirty_ui(self) -> None:
        self.dirty_badge.hide()
        self.dirty_badge.setToolTip("")
        self.btn_reset_changes.setEnabled(False)
        self.btn_reset_changes.setToolTip("")

    def reset_unsaved_changes(self) -> None:
        self.enumerate_inputs()
        self.enumerate_outputs(use_saved=True)
        self.sync_from_options()
        self.show_feedback("Несохранённые изменения отменены.")

    def sync_from_options(self) -> None:
        self._syncing = True
        try:
            opts = self.desktop.options
            migrated_ruslan = opts.get("voice") == "ruslan"
            if migrated_ruslan:
                opts["voice"] = "edge"
            saved_vp = self._saved_voice_prefs()
            ui_voice = "edge" if migrated_ruslan else self._saved_ui_voice(opts, saved_vp)
            is_local = ui_voice != "svetlana_edge"
            opts["voice_acoustics"] = saved_vp["acoustics"]
            opts["reply_pace"] = saved_vp["reply_pace"]
            opts["voice_register"] = str(saved_vp.get("voice_register") or "auto")
            opts["stt_engine"] = saved_vp["stt_engine"]
            opts["llm_mode"] = str(saved_vp.get("llm_mode") or "auto_hybrid")
            opts["llm_ctx_size"] = int(saved_vp.get("llm_ctx_size", 4096) or 4096)
            opts["gpu_idle_park_sec"] = saved_vp.get("gpu_idle_park_sec", 1200)
            opts["live_streaming_dictation"] = bool(saved_vp.get("live_streaming_dictation", True))
            opts["dialogue_followup_window"] = bool(saved_vp.get("dialogue_followup_window", True))
            from skynet.nlu.tts_local_v2 import voice_prefs_path

            prof_p = None if self.desktop.host.closed else self.desktop.host.profile.path
            has_vp = bool(prof_p is not None and voice_prefs_path(prof_p).is_file())
            opts["orb_style"] = str(saved_vp.get("orb_style") or "salvation_ruby")
            opts["orb_voice_wave"] = bool(saved_vp.get("orb_voice_wave", True))
            opts["stage_neural_bg"] = bool(saved_vp.get("stage_neural_bg", True))
            if has_vp or "show_stage_hud" not in opts:
                opts["show_stage_hud"] = bool(saved_vp.get("show_stage_hud", True))
            opts["eco_battery_mode"] = bool(saved_vp.get("eco_battery_mode", True))
            opts["local_neural_tts"] = is_local
            opts["modern_female_fallback"] = True
            if hasattr(self.desktop, "speech") and hasattr(self.desktop.speech, "set_local_neural_mode"):
                self.desktop.speech.set_local_neural_mode(is_local)
            if hasattr(self.desktop, "speech") and hasattr(self.desktop.speech, "set_local_stt_mode"):
                prof_path = None if self.desktop.host.closed else self.desktop.host.profile.path
                self.desktop.speech.set_local_stt_mode(saved_vp["stt_engine"], profile_path=prof_path)
            if hasattr(self.desktop, "speech") and hasattr(self.desktop.speech, "set_gpu_idle_park_sec"):
                self.desktop.speech.set_gpu_idle_park_sec(saved_vp.get("gpu_idle_park_sec", 1200), async_rpc=True)
            if hasattr(self.desktop, "speech") and hasattr(self.desktop.speech, "set_live_streaming_dictation"):
                self.desktop.speech.set_live_streaming_dictation(bool(saved_vp.get("live_streaming_dictation", True)))
            spoken_mode = self._saved_spoken_mode()
            for key, w in self._controls.items():
                if key == "spoken_mode":
                    val = spoken_mode
                elif key == "spoken":
                    val = spoken_mode != "off"
                elif key == "voice":
                    val = ui_voice
                elif key == "voice_acoustics":
                    val = saved_vp["acoustics"]
                elif key == "reply_pace":
                    val = saved_vp["reply_pace"]
                elif key == "voice_register":
                    val = str(saved_vp.get("voice_register") or "auto")
                elif key == "stt_engine":
                    val = saved_vp["stt_engine"]
                elif key == "llm_mode":
                    val = str(saved_vp.get("llm_mode") or "auto_hybrid")
                elif key == "llm_ctx_size":
                    val = int(saved_vp.get("llm_ctx_size", 4096) or 4096)
                elif key == "gpu_idle_park_sec":
                    val = saved_vp.get("gpu_idle_park_sec", 1200)
                elif key == "live_streaming_dictation":
                    val = bool(saved_vp.get("live_streaming_dictation", True))
                elif key == "dialogue_followup_window":
                    val = bool(saved_vp.get("dialogue_followup_window", True))
                elif key == "orb_style":
                    val = str(opts.get("orb_style") or "salvation_ruby")
                elif key == "orb_voice_wave":
                    val = bool(opts.get("orb_voice_wave", True))
                elif key == "stage_neural_bg":
                    val = bool(opts.get("stage_neural_bg", True))
                elif key == "global_hotkey":
                    val = opts.get("global_hotkey", True)
                elif key == "show_stage_hud":
                    val = opts.get("show_stage_hud", True)
                elif key == "eco_battery_mode":
                    val = opts.get("eco_battery_mode", True)
                elif key == "audio_ducking":
                    val = opts.get("audio_ducking", True)
                elif key == "command_window":
                    val = opts.get("command_window", True)
                elif key == "command_window_sec":
                    val = int(opts.get("command_window_sec", 8))
                elif key == "music_target":
                    val = opts.get("music_target", "yandex_music")
                else:
                    val = opts.get(key)
                if isinstance(w, QCheckBox):
                    w.setChecked(bool(val))
                elif isinstance(w, QSpinBox) and val is not None:
                    w.setValue(int(val))
                    sl = self._sliders.get(key)
                    if sl is not None:
                        sl.blockSignals(True)
                        try:
                            sl.setValue(int(val))
                        finally:
                            sl.blockSignals(False)
                elif isinstance(w, QComboBox):
                    idx = w.findData(val)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif isinstance(w, QLineEdit):
                    w.setText(str(val or ""))
            self.sites_edit.setText(" ".join(sorted(self.desktop.port.sites)))
            self._sync_voice_acoustics_enabled()
            self._apply_voice_register_lock_ui()
            self._recycle_toggled_off = False
            self._clear_dirty_ui()
            self.pack_view.refresh()
            self._sync_c4_card_visibility()
            self.sync_speaker_passport_ui()
        finally:
            self._syncing = False
        self.revert_orb_style_preview()

    def _on_orb_style_preview_changed(self) -> None:
        if self._syncing:
            return
        cb = self._controls.get("orb_style")
        if not isinstance(cb, QComboBox):
            return
        style_val = str(cb.currentData() or "salvation_ruby")
        shell = getattr(self.desktop, "modern_shell", None)
        if shell is not None and hasattr(shell, "orb") and hasattr(shell.orb, "set_style"):
            shell.orb.set_style(style_val)
            exp = getattr(shell, "expanded", None)
            if exp is not None:
                exp.update()
            comp = getattr(shell, "compact", None)
            if comp is not None:
                comp._orb_style = style_val
                comp.update()

    def _on_orb_voice_wave_preview_changed(self) -> None:
        if self._syncing:
            return
        chk = self._controls.get("orb_voice_wave")
        if not isinstance(chk, QCheckBox):
            return
        wave_val = bool(chk.isChecked())
        shell = getattr(self.desktop, "modern_shell", None)
        if shell is not None and hasattr(shell, "orb") and hasattr(shell.orb, "set_voice_wave"):
            shell.orb.set_voice_wave(wave_val)
            exp = getattr(shell, "expanded", None)
            if exp is not None:
                exp.update()

    def revert_orb_style_preview(self) -> None:
        saved_style = str(self.desktop.options.get("orb_style") or "salvation_ruby")
        saved_wave = bool(self.desktop.options.get("orb_voice_wave", True))
        shell = getattr(self.desktop, "modern_shell", None)
        if shell is None:
            return
        state = getattr(shell, "state", None)
        if state is not None and hasattr(state, "orb_style"):
            state.orb_style = saved_style
        if state is not None and hasattr(state, "orb_voice_wave"):
            state.orb_voice_wave = saved_wave
        orb = getattr(shell, "orb", None)
        if orb is not None and hasattr(orb, "set_style"):
            orb.set_style(saved_style)
        if orb is not None and hasattr(orb, "set_voice_wave"):
            orb.set_voice_wave(saved_wave)
        exp = getattr(shell, "expanded", None)
        if exp is not None:
            exp._orb_style = saved_style
            exp._orb_voice_wave = saved_wave
            mounted = getattr(exp, "_mounted_orb", None)
            if mounted is not None and mounted is not orb:
                if hasattr(mounted, "set_style"):
                    mounted.set_style(saved_style)
                if hasattr(mounted, "set_voice_wave"):
                    mounted.set_voice_wave(saved_wave)
            exp.update()
        comp = getattr(shell, "compact", None)
        if comp is not None:
            comp._orb_style = saved_style
            comp.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._speaker_recording_busy and not self._speaker_wizard_mode:
            self.sync_speaker_passport_ui()
        if not self._syncing:
            self._on_orb_style_preview_changed()
            self._on_orb_voice_wave_preview_changed()

    def hideEvent(self, event) -> None:
        if self._speaker_recording_busy or self._speaker_was_standby or self._speaker_wizard_mode:
            self.cancel_speaker_wizard()
        super().hideEvent(event)
        self.revert_orb_style_preview()

    def _on_recycle_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._recycle_toggled_off = not bool(checked)

    def _on_spoken_mode_changed(self) -> None:
        if self._syncing:
            return
        cb = self._controls.get("spoken_mode")
        chk = self._controls.get("spoken")
        if isinstance(cb, QComboBox) and isinstance(chk, QCheckBox):
            mode = str(cb.currentData() or "off")
            self._syncing = True
            try:
                chk.setChecked(mode != "off")
            finally:
                self._syncing = False
        self._mark_dirty()

    def _on_spoken_checkbox_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        cb = self._controls.get("spoken_mode")
        if isinstance(cb, QComboBox):
            cur = str(cb.currentData() or "off")
            target = "off" if not checked else (cur if cur != "off" else "always")
            idx = cb.findData(target)
            if idx >= 0:
                self._syncing = True
                try:
                    cb.setCurrentIndex(idx)
                finally:
                    self._syncing = False
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        if self._syncing:
            return
        changed = self._unsaved_field_labels()
        if not changed:
            self._clear_dirty_ui()
            return
        tip = "Изменено: " + ", ".join(changed)
        self.dirty_badge.setText(f"Есть неприменённые изменения ({len(changed)})")
        self.dirty_badge.setToolTip(tip)
        self.dirty_badge.show()
        self.btn_reset_changes.setEnabled(True)
        self.btn_reset_changes.setToolTip(tip)

    def show_feedback(self, text: str) -> None:
        self.settings_feedback.setText(text)
        self.settings_feedback.setVisible(bool(text))

    def _push_to_desktop_widgets(self) -> None:
        """Copy ONLY general settings into Desktop widgets; NEVER touch RECORDING_OPTIONS (F06)."""
        d = self.desktop
        spoken_cb = self._controls.get("spoken_mode")
        mode = str(spoken_cb.currentData() or "off") if isinstance(spoken_cb, QComboBox) else "off"
        if mode not in ("always", "voice_only", "off"):
            mode = "off"
        spoken_chk = self._controls.get("spoken")
        if isinstance(spoken_chk, QCheckBox):
            prev_sync = self._syncing
            self._syncing = True
            try:
                spoken_chk.setChecked(mode != "off")
            finally:
                self._syncing = prev_sync
        for key, w in self._controls.items():
            if key not in d.widgets:
                continue
            target = d.widgets[key]
            if isinstance(w, QCheckBox) and isinstance(target, QCheckBox):
                target.setChecked(w.isChecked())
            elif isinstance(w, QSpinBox) and isinstance(target, QSpinBox):
                target.setValue(w.value())
            elif isinstance(w, QComboBox) and isinstance(target, QComboBox):
                val = w.currentData()
                if key == "voice" and val == "svetlana_edge":
                    val = "edge"
                idx = target.findData(val)
                if idx < 0:
                    target.addItem(w.currentText(), val)
                    idx = target.count() - 1
                target.setCurrentIndex(idx)
            elif isinstance(w, QLineEdit) and isinstance(target, QLineEdit):
                target.setText(w.text())
        if "spoken" in d.widgets and isinstance(d.widgets["spoken"], QCheckBox):
            d.widgets["spoken"].setChecked(mode != "off")
        d.sites.setText(self.sites_edit.text())

    def save_settings(self) -> None:
        """Atomic R39 save via Desktop.save(recording=False). Header VoiceState is never overwritten."""
        self._push_to_desktop_widgets()
        d = self.desktop
        was_recycle = bool(d.options.get("recycle", False))
        mode = str(self._controls["spoken_mode"].currentData() or "off")
        if mode not in ("always", "voice_only", "off"):
            mode = "off"
        if "spoken" in d.widgets and isinstance(d.widgets["spoken"], QCheckBox):
            d.widgets["spoken"].setChecked(mode != "off")
        hotkey_enabled = bool(self._controls["global_hotkey"].isChecked())
        orb_style_val = str(self._controls["orb_style"].currentData() or "salvation_ruby")
        orb_wave_val = bool(self._controls["orb_voice_wave"].isChecked())
        neural_bg_val = bool(self._controls["stage_neural_bg"].isChecked())
        hud_enabled = bool(self._controls["show_stage_hud"].isChecked())
        eco_battery_val = bool(self._controls["eco_battery_mode"].isChecked())
        ducking_enabled = bool(self._controls["audio_ducking"].isChecked())
        cw_enabled = bool(self._controls["command_window"].isChecked())
        cw_sec = int(self._controls["command_window_sec"].value())
        d.options_pending_ui = {
            "ui_mode": self._controls["ui_mode"].currentData(),
            "compact_mode": self._controls["compact_mode"].currentData(),
            "spoken_mode": mode,
            "global_hotkey": hotkey_enabled,
            "show_stage_hud": hud_enabled,
            "audio_ducking": ducking_enabled,
            "command_window": cw_enabled,
            "command_window_sec": cw_sec,
            "music_target": self._controls["music_target"].currentData(),
        }
        ui_voice = str(self._controls["voice"].currentData() or "edge")
        engine_val = "svetlana_cloud" if ui_voice == "svetlana_edge" else "skynet_local"
        is_local = ui_voice != "svetlana_edge"
        prev_local_mode = getattr(d.speech, "_local_neural_mode", True)
        if is_local and hasattr(d.speech, "set_local_neural_mode"):
            d.speech.set_local_neural_mode(True)
        d.save(recording=False)
        msg = d.saved.text()
        if msg.startswith("Сохранено."):
            from skynet.nlu.tts_local_v2 import save_voice_prefs

            ac_val = str(self._controls["voice_acoustics"].currentData() or "mainframe_hall")
            rp_val = str(self._controls["reply_pace"].currentData() or "auto")
            vr_val = str(self._controls["voice_register"].currentData() or "auto")
            stt_val = str(self._controls["stt_engine"].currentData() or "auto_hybrid")
            llm_val = str(self._controls["llm_mode"].currentData() or "auto_hybrid")
            raw_ctx_data = self._controls["llm_ctx_size"].currentData()
            llm_ctx_val = raw_ctx_data if type(raw_ctx_data) is int else 4096
            raw_idle_data = self._controls["gpu_idle_park_sec"].currentData()
            gpu_idle_val = raw_idle_data if type(raw_idle_data) is int else 1200
            live_dict_val = bool(self._controls["live_streaming_dictation"].isChecked())
            dialogue_fw_val = bool(self._controls["dialogue_followup_window"].isChecked())
            d.options["voice_acoustics"] = ac_val
            d.options["reply_pace"] = rp_val
            d.options["voice_register"] = vr_val
            d.options["stt_engine"] = stt_val
            d.options["llm_mode"] = llm_val
            d.options["llm_ctx_size"] = llm_ctx_val
            d.options["gpu_idle_park_sec"] = gpu_idle_val
            d.options["live_streaming_dictation"] = live_dict_val
            d.options["dialogue_followup_window"] = dialogue_fw_val
            d.options["orb_style"] = orb_style_val
            d.options["orb_voice_wave"] = orb_wave_val
            d.options["stage_neural_bg"] = neural_bg_val
            d.options["show_stage_hud"] = hud_enabled
            d.options["eco_battery_mode"] = eco_battery_val
            d.options["local_neural_tts"] = is_local
            d.options["modern_female_fallback"] = True
            if not d.host.closed:
                try:
                    save_voice_prefs(
                        d.host.profile.path,
                        engine=engine_val,
                        acoustics=ac_val,
                        reply_pace=rp_val,
                        voice_register=vr_val,
                        stt_engine=stt_val,
                        llm_mode=llm_val,
                        llm_ctx_size=llm_ctx_val,
                        gpu_idle_park_sec=gpu_idle_val,
                        live_streaming_dictation=live_dict_val,
                        dialogue_followup_window=dialogue_fw_val,
                        orb_style=orb_style_val,
                        orb_voice_wave=orb_wave_val,
                        stage_neural_bg=neural_bg_val,
                        show_stage_hud=hud_enabled,
                        eco_battery_mode=eco_battery_val,
                    )
                except (OSError, ValueError):
                    pass
            if getattr(d, "modern_shell", None) is not None and hasattr(d.modern_shell, "_configure_local_neural_speech"):
                d.modern_shell._configure_local_neural_speech()
                cp = getattr(d.modern_shell, "chat_page", None)
                if cp is not None and hasattr(cp, "set_chat_brain_mode"):
                    if llm_val == "moe_35b" and cp._chat_brain_mode == "auto_8b":
                        cp.set_chat_brain_mode("moe_35b")
                    elif llm_val in ("auto_hybrid", "gpu_8b") and cp._chat_brain_mode == "moe_35b":
                        cp.set_chat_brain_mode("auto_8b")
                    elif hasattr(cp, "_sync_contour_badge"):
                        cp._sync_contour_badge()
            else:
                if hasattr(d.speech, "set_local_neural_mode"):
                    d.speech.set_local_neural_mode(is_local)
                if hasattr(d.speech, "set_local_stt_mode"):
                    prof_path = None if d.host.closed else d.host.profile.path
                    d.speech.set_local_stt_mode(stt_val, profile_path=prof_path)
                if hasattr(d.speech, "set_gpu_idle_park_sec"):
                    d.speech.set_gpu_idle_park_sec(gpu_idle_val, async_rpc=True)
                if hasattr(d.speech, "set_live_streaming_dictation"):
                    d.speech.set_live_streaming_dictation(live_dict_val)
            if not is_local and callable(getattr(d, "sync_edge_prewarm", None)):
                d.sync_edge_prewarm()
        elif hasattr(d.speech, "set_local_neural_mode"):
            d.speech.set_local_neural_mode(prev_local_mode)
        self.show_feedback(msg)
        if msg.startswith("Сохранено."):
            if not d.options.get("network"):
                prev_sync = self._syncing
                self._syncing = True
                try:
                    self.sites_edit.clear()
                finally:
                    self._syncing = prev_sync
            self._clear_dirty_ui()
            if getattr(d, "modern_shell", None) is not None and hasattr(d.modern_shell, "state"):
                shell = d.modern_shell
                if hasattr(shell, "orb") and hasattr(shell.orb, "set_style"):
                    shell.orb.set_style(orb_style_val)
                if hasattr(shell, "orb") and hasattr(shell.orb, "set_voice_wave"):
                    shell.orb.set_voice_wave(orb_wave_val)
                if hasattr(shell.state, "spoken_mode"):
                    shell.state.spoken_mode = str(d.options.get("spoken_mode", mode))
                if hasattr(shell.state, "orb_style"):
                    shell.state.orb_style = orb_style_val
                if hasattr(shell.state, "orb_voice_wave"):
                    shell.state.orb_voice_wave = orb_wave_val
                if hasattr(shell.state, "stage_neural_bg"):
                    shell.state.stage_neural_bg = neural_bg_val
                if hasattr(shell.state, "show_stage_hud"):
                    shell.state.show_stage_hud = hud_enabled
                if hasattr(shell, "expanded"):
                    shell.expanded.apply_state(shell.state)
                    shell.expanded.update()
                if hasattr(shell, "compact"):
                    shell.compact._orb_style = orb_style_val
                    shell.compact._stage_neural_bg = neural_bg_val
                    if hasattr(shell.compact, "_sync_neural_timer"):
                        shell.compact._sync_neural_timer()
                    shell.compact.update()
                if hasattr(shell, "_sync_power_profile"):
                    shell._sync_power_profile(force=True)
                if hasattr(shell, "_sync_stage_telemetry_timer"):
                    shell._sync_stage_telemetry_timer(sample_now=True)
                if hasattr(shell, "_recycle_manually_disabled_in_session"):
                    now_recycle = bool(d.options.get("recycle", False))
                    if now_recycle:
                        shell._recycle_manually_disabled_in_session = False
                    elif was_recycle or self._recycle_toggled_off:
                        shell._recycle_manually_disabled_in_session = True
            self._recycle_toggled_off = False
            self.compact_mode_changed.emit(str(d.options.get("compact_mode", "B")))
            self.global_hotkey_changed.emit(bool(d.options.get("global_hotkey", hotkey_enabled)))

    def _preview_voice(self) -> None:
        d = self.desktop
        if d.worker or d.standby or d.host.pending:
            self.show_feedback("Завершите текущий запрос и выключите микрофон перед проверкой.")
            return
        voice_cb = self._controls.get("voice")
        ui_voice = str(voice_cb.currentData() or "edge") if isinstance(voice_cb, QComboBox) else "edge"
        is_local = ui_voice != "svetlana_edge"
        opts = dict(d.options)
        opts["voice"] = "edge" if ui_voice in ("edge", "svetlana_edge") else ui_voice
        gain_w = self._controls.get("gain")
        if isinstance(gain_w, QSpinBox):
            opts["gain"] = int(gain_w.value())
        speed_w = self._controls.get("speed")
        if isinstance(speed_w, QSpinBox):
            opts["speed"] = int(speed_w.value())
        ac_cb = self._controls.get("voice_acoustics")
        if isinstance(ac_cb, QComboBox):
            opts["voice_acoustics"] = str(ac_cb.currentData() or "mainframe_hall")
        opts["interrupt"] = False
        opts["local_neural_tts"] = is_local
        opts["modern_female_fallback"] = True
        opts["live_audio_heal"] = bool(not d.smoke and QApplication.platformName().lower() != "offscreen")
        if opts["voice"] == "edge" and not d.host.closed:
            from skynet.profile import tts_cache_dir

            opts["online_once"] = True
            opts["edge_direct"] = True
            opts["tts_cache_dir"] = tts_cache_dir(d.host.profile.path)
        d.saved.setText("Проверяю выбранный голос…")
        self.show_feedback(d.saved.text())
        d.audio("preview", lambda cancel: d.speech.speak("Скайнет на связи.", opts, cancel))

    def refresh_import_sources(self) -> None:
        self.import_wizard.refresh_sources()
        self._sync_import_wizard_visibility()

    # ------------------------------------------------------------------
    # Multi-User Speaker ID Passport UI
    # ------------------------------------------------------------------

    def _speaker_store(self):
        from skynet.nlu.speaker_id_v2 import SpeakerPassportStoreV2

        if self.desktop.host.closed:
            return None
        return SpeakerPassportStoreV2(self.desktop.host.profile.path)

    def _build_speaker_passport_panel(self, parent_card: QFrame) -> QFrame:
        panel = QFrame(parent_card)
        panel.setObjectName("SpeakerPassportPanel")
        panel.setMinimumWidth(0)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(7)

        hdr_lbl = QLabel("ДОВЕРЕННЫЕ ГОЛОСА · SPEAKER ID (ВРЕМЕННО ОТКЛЮЧЕНО · В ДОРАБОТКЕ)", panel)
        hdr_lbl.setObjectName("SpeakerPassportCap")
        hdr_lbl.setTextFormat(Qt.PlainText)
        hdr_lbl.setWordWrap(True)
        hdr_lbl.setMinimumWidth(0)
        hdr_lbl.setStyleSheet(
            "color:#86efe0;font-size:11px;font-weight:700;letter-spacing:0.6px;border:none;background:transparent;"
        )
        self.speaker_passport_header_label = hdr_lbl
        lay.addWidget(hdr_lbl)

        top = _CompactFlowLayout(h_spacing=10, v_spacing=6)
        self.chk_speaker_id = _ThemedCheckBox("Проверка голоса (Speaker ID)", panel)
        self.chk_speaker_id.setToolTip(
            "Мгновенное включение/отключение фильтра тембра в 1 клик без удаления сохранённых профилей"
        )
        self.chk_speaker_id.toggled.connect(self._on_speaker_master_toggled)

        self.cb_speaker_strictness = _WheelSafeComboBox(panel)
        self.cb_speaker_strictness.setMinimumWidth(308)
        self.cb_speaker_strictness.setMaximumWidth(368)
        self.cb_speaker_strictness.addItem("Мягкий · прощает простуду и шёпот", "soft")
        self.cb_speaker_strictness.addItem("Стандартный", "standard")
        self.cb_speaker_strictness.addItem("Строгий", "strict")
        self.cb_speaker_strictness.currentIndexChanged.connect(self._on_speaker_strictness_changed)

        self.btn_add_speaker_voice = QPushButton("+ Добавить голос", panel)
        self.btn_add_speaker_voice.setObjectName("PrimaryBtn")
        self.btn_add_speaker_voice.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.btn_add_speaker_voice.setCursor(Qt.PointingHandCursor)
        self.btn_add_speaker_voice.clicked.connect(self.open_speaker_enroll_wizard)

        top.addWidget(self.chk_speaker_id)
        top.addWidget(self.cb_speaker_strictness)
        top.addWidget(self.btn_add_speaker_voice)
        lay.addLayout(top)

        self.speaker_explain_label = QLabel(
            "Защищает команды от чужих голосов, фильмов и Discord. Если вы или близкие приболели и голос осип — "
            "временно выключите тумблер одним кликом, все записанные голоса сохранятся.",
            panel,
        )
        self.speaker_explain_label.setObjectName("MutedNote")
        self.speaker_explain_label.setTextFormat(Qt.PlainText)
        self.speaker_explain_label.setWordWrap(True)
        self.speaker_explain_label.setMinimumWidth(0)
        lay.addWidget(self.speaker_explain_label)

        self.speaker_status_label = QLabel("", panel)
        self.speaker_status_label.setTextFormat(Qt.PlainText)
        self.speaker_status_label.setWordWrap(True)
        self.speaker_status_label.setMinimumWidth(0)
        self.speaker_status_label.setStyleSheet("color:#9debe0;font-size:11.5px;border:none;background:transparent;")
        self.speaker_status_label.hide()
        lay.addWidget(self.speaker_status_label)

        self.speaker_profiles_host = QWidget(panel)
        self.speaker_profiles_host.setObjectName("SpeakerProfilesHost")
        self.speaker_profiles_host.setMinimumWidth(0)
        self.speaker_profiles_host.setStyleSheet("QWidget#SpeakerProfilesHost { background: transparent; }")
        self.speaker_profiles_layout = QVBoxLayout(self.speaker_profiles_host)
        self.speaker_profiles_layout.setContentsMargins(0, 0, 0, 0)
        self.speaker_profiles_layout.setSpacing(5)
        lay.addWidget(self.speaker_profiles_host)

        # Inline 3-step voice enrollment / +Sample wizard (ZERO modal dialogs!)
        wiz = QFrame(panel)
        wiz.setObjectName("SpeakerEnrollWizard")
        wiz.setMinimumWidth(0)
        wlay = QVBoxLayout(wiz)
        wlay.setContentsMargins(10, 8, 10, 8)
        wlay.setSpacing(6)

        self.speaker_wizard_meta_widget = QWidget(wiz)
        self.speaker_wizard_meta_widget.setObjectName("SpeakerWizardMetaWidget")
        self.speaker_wizard_meta_widget.setStyleSheet("QWidget#SpeakerWizardMetaWidget { background: transparent; }")
        meta_lay = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        meta_lay.setContentsMargins(0, 0, 0, 0)
        self.speaker_name_edit = QLineEdit(self.speaker_wizard_meta_widget)
        self.speaker_name_edit.setMaxLength(32)
        self.speaker_name_edit.setPlaceholderText("Имя профиля (напр. Сергей)")
        self.speaker_name_edit.setMinimumWidth(140)
        self.speaker_name_edit.setMaximumWidth(210)
        self.speaker_role_combo = _WheelSafeComboBox(self.speaker_wizard_meta_widget)
        self.speaker_role_combo.setMinimumWidth(284)
        self.speaker_role_combo.setMaximumWidth(348)
        self.speaker_role_combo.addItem("Владелец · полный доступ", "owner")
        self.speaker_role_combo.addItem("Домашний · без системных действий", "guest")
        meta_lay.addWidget(self.speaker_name_edit)
        meta_lay.addWidget(self.speaker_role_combo)
        self.speaker_wizard_meta_widget.setLayout(meta_lay)
        wlay.addWidget(self.speaker_wizard_meta_widget)

        self.speaker_wizard_step_label = QLabel("", wiz)
        self.speaker_wizard_step_label.setTextFormat(Qt.PlainText)
        self.speaker_wizard_step_label.setWordWrap(True)
        self.speaker_wizard_step_label.setMinimumWidth(0)
        self.speaker_wizard_step_label.setStyleSheet("color:#e9f8f5;font-size:12px;font-weight:600;")
        wlay.addWidget(self.speaker_wizard_step_label)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.speaker_wizard_progress = QProgressBar(wiz)
        self.speaker_wizard_progress.setObjectName("StageHudBar")
        self.speaker_wizard_progress.setRange(0, 300)
        self.speaker_wizard_progress.setValue(0)
        self.speaker_wizard_progress.setTextVisible(False)
        self.speaker_wizard_progress.setFixedHeight(8)
        self.speaker_wizard_progress.setMinimumWidth(90)
        self.btn_speaker_record = QPushButton("Записать фразу 1 из 3 (~3 с)", wiz)
        self.btn_speaker_record.setObjectName("PrimaryBtn")
        self.btn_speaker_record.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.btn_speaker_record.setCursor(Qt.PointingHandCursor)
        self.btn_speaker_record.clicked.connect(self.trigger_speaker_record_step)
        self.btn_speaker_cancel = QPushButton("Отмена", wiz)
        self.btn_speaker_cancel.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.btn_speaker_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_speaker_cancel.clicked.connect(self.cancel_speaker_wizard)
        act_row.addWidget(self.speaker_wizard_progress, 1)
        act_row.addWidget(self.btn_speaker_record, 0)
        act_row.addWidget(self.btn_speaker_cancel, 0)
        wlay.addLayout(act_row)

        self.speaker_wizard_frame = wiz
        wiz.hide()
        lay.addWidget(wiz)
        return panel

    def _set_speaker_status(self, text: str, *, is_warn: bool = False) -> None:
        msg = str(text or "").strip()
        if not msg:
            self.speaker_status_label.clear()
            self.speaker_status_label.hide()
            return
        color = "#ffd27a" if is_warn else "#9debe0"
        self.speaker_status_label.setStyleSheet(
            f"color:{color};font-size:11.5px;border:none;background:transparent;"
        )
        self.speaker_status_label.setText(msg)
        self.speaker_status_label.show()

    def _build_speaker_profile_row(self, prof) -> QFrame:
        from skynet.nlu.speaker_id_v2 import MAX_SAMPLES_PER_PROFILE

        row = QFrame(self.speaker_profiles_host)
        row.setObjectName("SpeakerProfileRow")
        row.setMinimumWidth(0)
        rl = _CompactFlowLayout(h_spacing=8, v_spacing=5)
        rl.setContentsMargins(10, 6, 10, 6)

        chk_en = _ThemedCheckBox("", row)
        chk_en.setChecked(bool(prof.enabled))
        chk_en.setToolTip("Включить или временно выключить этот профиль голоса")
        chk_en.toggled.connect(lambda c, pid=prof.profile_id: self._on_speaker_profile_toggled(pid, c))

        lbl_name = QLabel(prof.name, row)
        lbl_name.setTextFormat(Qt.PlainText)
        lbl_name.setStyleSheet("color:#eff9f7;font-size:12.5px;font-weight:700;border:none;background:transparent;")

        cb_role = _WheelSafeComboBox(row)
        cb_role.setMinimumWidth(138)
        cb_role.setMaximumWidth(160)
        cb_role.addItem("Владелец", "owner")
        cb_role.addItem("Домашний", "guest")
        r_idx = cb_role.findData(prof.role)
        if r_idx >= 0:
            cb_role.setCurrentIndex(r_idx)
        cb_role.currentIndexChanged.connect(
            lambda _i=0, cb_ref=cb_role, pid=prof.profile_id: self._on_speaker_profile_role_changed(
                pid, str(cb_ref.currentData() or "guest")
            )
        )

        lbl_samples = QLabel(f"Образцов: {prof.sample_count}", row)
        lbl_samples.setObjectName("MutedNote")
        lbl_samples.setTextFormat(Qt.PlainText)

        btn_sample = QPushButton("+ Образец", row)
        btn_sample.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        btn_sample.setEnabled(prof.sample_count < MAX_SAMPLES_PER_PROFILE)
        btn_sample.setToolTip("Дозаписать 1 фразу (~3 с) для второго микрофона, шёпота или при простуде")
        btn_sample.setCursor(Qt.PointingHandCursor)
        btn_sample.clicked.connect(lambda _c=False, pid=prof.profile_id: self.open_speaker_append_sample(pid))

        btn_del = QPushButton("Удалить", row)
        btn_del.setObjectName("DangerBtn")
        btn_del.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        btn_del.setCursor(Qt.PointingHandCursor)
        btn_del.clicked.connect(lambda _c=False, pid=prof.profile_id: self._on_speaker_profile_delete(pid))

        rl.addWidget(chk_en)
        rl.addWidget(lbl_name)
        rl.addWidget(cb_role)
        rl.addWidget(lbl_samples)
        rl.addWidget(btn_sample)
        rl.addWidget(btn_del)
        row.setLayout(rl)

        row.profile_id = prof.profile_id  # type: ignore[attr-defined]
        row.chk_enabled = chk_en  # type: ignore[attr-defined]
        row.lbl_name = lbl_name  # type: ignore[attr-defined]
        row.cb_role = cb_role  # type: ignore[attr-defined]
        row.lbl_samples = lbl_samples  # type: ignore[attr-defined]
        row.btn_add_sample = btn_sample  # type: ignore[attr-defined]
        row.btn_delete = btn_del  # type: ignore[attr-defined]
        return row

    def sync_speaker_passport_ui(self, *, keep_status: bool = False) -> None:
        from skynet.nlu.speaker_id_v2 import (
            EXPERIMENTAL_LOCKED_TOOLTIP_RU,
            EXPERIMENTAL_SPEAKER_ID_LOCKED,
            MAX_SPEAKER_PROFILES,
            NO_OWNER_PASSTHROUGH_HINT_RU,
            SPEAKER_ID_LOCKED_EXPLAIN_RU,
            SPEAKER_ID_LOCKED_HEADER_RU,
        )

        store = self._speaker_store()
        if store is None or not hasattr(self, "chk_speaker_id"):
            return
        locked = bool(EXPERIMENTAL_SPEAKER_ID_LOCKED)
        self._speaker_syncing = True
        try:
            if hasattr(self, "speaker_passport_panel"):
                self.speaker_passport_panel.setProperty("locked", locked)
                self.speaker_passport_panel.style().unpolish(self.speaker_passport_panel)
                self.speaker_passport_panel.style().polish(self.speaker_passport_panel)
            if hasattr(self, "speaker_passport_header_label"):
                if locked:
                    self.speaker_passport_header_label.setText(SPEAKER_ID_LOCKED_HEADER_RU)
                    self.speaker_passport_header_label.setStyleSheet(
                        "color:#7b9994;font-size:11px;font-weight:700;letter-spacing:0.6px;border:none;background:transparent;"
                    )
                else:
                    self.speaker_passport_header_label.setText("ДОВЕРЕННЫЕ ГОЛОСА · SPEAKER ID (CPU · 0 МБ VRAM)")
                    self.speaker_passport_header_label.setStyleSheet(
                        "color:#86efe0;font-size:11px;font-weight:700;letter-spacing:0.6px;border:none;background:transparent;"
                    )
            if hasattr(self, "speaker_explain_label"):
                self.speaker_explain_label.setText(
                    SPEAKER_ID_LOCKED_EXPLAIN_RU
                    if locked
                    else (
                        "Защищает команды от чужих голосов, фильмов и Discord. Если вы или близкие приболели и голос осип — "
                        "временно выключите тумблер одним кликом, все записанные голоса сохранятся."
                    )
                )

            self.chk_speaker_id.setChecked(False if locked else store.enabled)
            if locked and hasattr(self.chk_speaker_id, "_anim"):
                self.chk_speaker_id._anim.stop()
                self.chk_speaker_id._knob_pos = 0.0
            self.chk_speaker_id.setEnabled(not locked)
            self.chk_speaker_id.setToolTip(
                EXPERIMENTAL_LOCKED_TOOLTIP_RU
                if locked
                else "Мгновенное включение/отключение фильтра тембра в 1 клик без удаления сохранённых профилей"
            )
            s_idx = self.cb_speaker_strictness.findData(store.strictness)
            if s_idx >= 0:
                self.cb_speaker_strictness.setCurrentIndex(s_idx)
            self.cb_speaker_strictness.setEnabled(not locked)
            self.cb_speaker_strictness.setToolTip(
                EXPERIMENTAL_LOCKED_TOOLTIP_RU if locked else "Строгость акустической проверки тембра"
            )

            while self.speaker_profiles_layout.count() > 0:
                item = self.speaker_profiles_layout.takeAt(0)
                w = item.widget() if item is not None else None
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
            self.speaker_profile_cards.clear()

            profiles = store.profiles
            for pr in profiles:
                card = self._build_speaker_profile_row(pr)
                if locked:
                    card.chk_enabled.setEnabled(False)
                    card.cb_role.setEnabled(False)
                    card.btn_add_sample.setEnabled(False)
                    card.btn_delete.setEnabled(False)
                    card.lbl_name.setStyleSheet(
                        "color:#6f8683;font-size:12.5px;font-weight:700;border:none;background:transparent;"
                    )
                self.speaker_profiles_layout.addWidget(card)
                self.speaker_profile_cards.append(card)
            self.speaker_profiles_host.setVisible(bool(profiles))
            self.btn_add_speaker_voice.setEnabled(
                (not locked) and len(profiles) < MAX_SPEAKER_PROFILES and not self._speaker_recording_busy
            )
            self.btn_add_speaker_voice.setToolTip(
                EXPERIMENTAL_LOCKED_TOOLTIP_RU if locked else "Добавить доверенный профиль голоса"
            )
            if locked:
                self.speaker_wizard_frame.hide()
                self._set_speaker_status("")
            elif not keep_status:
                if store.enabled and not store.has_active_owner():
                    self._set_speaker_status(
                        f"{NO_OWNER_PASSTHROUGH_HINT_RU} — пока фильтр пропускает команды в прозрачном режиме.",
                        is_warn=True,
                    )
                else:
                    self._set_speaker_status("")
        finally:
            self._speaker_syncing = False

    def _on_speaker_master_toggled(self, checked: bool) -> None:
        from skynet.nlu.speaker_id_v2 import EXPERIMENTAL_SPEAKER_ID_LOCKED

        if self._speaker_syncing or EXPERIMENTAL_SPEAKER_ID_LOCKED:
            return
        store = self._speaker_store()
        if store is None:
            return
        store.set_enabled(bool(checked))
        cnt = len(store.profiles)
        if checked:
            if not store.has_active_owner():
                self._set_speaker_status(
                    "Запишите хотя бы один голос владельца — пока фильтр работает в прозрачном режиме.",
                    is_warn=True,
                )
            else:
                self._set_speaker_status(f"Проверка голоса включена (активных профилей: {len(store.active_profiles())}).")
        else:
            if cnt > 0:
                self._set_speaker_status(
                    f"Проверка голоса временно выключена. Сохранённые голоса ({cnt}) на месте."
                )
            else:
                self._set_speaker_status("")

    def _on_speaker_strictness_changed(self) -> None:
        from skynet.nlu.speaker_id_v2 import EXPERIMENTAL_SPEAKER_ID_LOCKED

        if self._speaker_syncing or EXPERIMENTAL_SPEAKER_ID_LOCKED:
            return
        store = self._speaker_store()
        if store is None:
            return
        val = str(self.cb_speaker_strictness.currentData() or "soft")
        store.set_strictness(val)

    def _on_speaker_profile_toggled(self, profile_id: str, checked: bool) -> None:
        from skynet.nlu.speaker_id_v2 import EXPERIMENTAL_SPEAKER_ID_LOCKED

        if self._speaker_syncing or EXPERIMENTAL_SPEAKER_ID_LOCKED:
            return
        store = self._speaker_store()
        if store is None:
            return
        ok, err = store.set_profile_enabled(profile_id, bool(checked))
        if not ok:
            self._set_speaker_status(err, is_warn=True)
            self.sync_speaker_passport_ui(keep_status=True)
            return
        self.sync_speaker_passport_ui()

    def _on_speaker_profile_role_changed(self, profile_id: str, role: str) -> None:
        from skynet.nlu.speaker_id_v2 import EXPERIMENTAL_SPEAKER_ID_LOCKED

        if self._speaker_syncing or EXPERIMENTAL_SPEAKER_ID_LOCKED:
            return
        store = self._speaker_store()
        if store is None:
            return
        ok, err = store.set_profile_role(profile_id, role)
        if not ok:
            self._set_speaker_status(err, is_warn=True)
            self.sync_speaker_passport_ui(keep_status=True)
            return
        self.sync_speaker_passport_ui()

    def _on_speaker_profile_delete(self, profile_id: str) -> None:
        from skynet.nlu.speaker_id_v2 import EXPERIMENTAL_SPEAKER_ID_LOCKED

        if self._speaker_recording_busy or EXPERIMENTAL_SPEAKER_ID_LOCKED:
            return
        store = self._speaker_store()
        if store is None:
            return
        ok, err = store.delete_profile(profile_id)
        if not ok:
            self._set_speaker_status(err, is_warn=True)
            return
        if self._speaker_wizard_mode == "append" and self._speaker_append_profile_id == profile_id:
            self.cancel_speaker_wizard()
        self._set_speaker_status("Профиль голоса удалён.")
        self.sync_speaker_passport_ui(keep_status=True)

    def set_speaker_pcm_injector(self, injector) -> None:
        """Install deterministic 16 kHz PCM16 provider for automated UI tests (0 physical mic dependency)."""
        self._speaker_pcm_injector = injector
        self._speaker_injector_calls = 0

    def open_speaker_enroll_wizard(self) -> None:
        from skynet.nlu.speaker_id_v2 import EXPERIMENTAL_SPEAKER_ID_LOCKED, MAX_SPEAKER_PROFILES

        if self._speaker_recording_busy or EXPERIMENTAL_SPEAKER_ID_LOCKED:
            return
        store = self._speaker_store()
        if store is None:
            return
        if len(store.profiles) >= MAX_SPEAKER_PROFILES:
            self._set_speaker_status(f"Достигнут лимит профилей ({MAX_SPEAKER_PROFILES}).", is_warn=True)
            return
        self._speaker_wizard_mode = "enroll"
        self._speaker_append_profile_id = ""
        self._speaker_collected_embs.clear()
        self.speaker_wizard_meta_widget.show()
        self.speaker_name_edit.setEnabled(True)
        self.speaker_role_combo.setEnabled(True)
        if not store.profiles:
            self.speaker_name_edit.setText("Сергей")
            self.speaker_role_combo.setCurrentIndex(0)
        else:
            self.speaker_name_edit.clear()
            self.speaker_role_combo.setCurrentIndex(1 if store.has_active_owner() else 0)
        self._update_speaker_wizard_step_ui()
        self.speaker_wizard_frame.show()
        install_ru_context_menu_tree(self.speaker_wizard_frame)

    def open_speaker_append_sample(self, profile_id: str) -> None:
        from skynet.nlu.speaker_id_v2 import EXPERIMENTAL_SPEAKER_ID_LOCKED, MAX_SAMPLES_PER_PROFILE

        if self._speaker_recording_busy or EXPERIMENTAL_SPEAKER_ID_LOCKED:
            return
        store = self._speaker_store()
        if store is None:
            return
        target = next((p for p in store.profiles if p.profile_id == profile_id), None)
        if target is None:
            return
        if target.sample_count >= MAX_SAMPLES_PER_PROFILE:
            self._set_speaker_status(
                f"У профиля «{target.name}» уже максимум образцов ({MAX_SAMPLES_PER_PROFILE}).",
                is_warn=True,
            )
            return
        self._speaker_wizard_mode = "append"
        self._speaker_append_profile_id = target.profile_id
        self._speaker_collected_embs.clear()
        self.speaker_wizard_meta_widget.hide()
        self.speaker_wizard_step_label.setText(
            f"Дозапись образца для «{target.name}» (~3 с) · Скажите любую команду "
            "(например, со второго микрофона, шёпотом или при простуде):"
        )
        self.speaker_wizard_progress.setRange(0, 100)
        self.speaker_wizard_progress.setValue(0)
        self.btn_speaker_record.setEnabled(True)
        self.btn_speaker_record.setText("Записать образец (~3 с)")
        self.speaker_wizard_frame.show()

    def _update_speaker_wizard_step_ui(self) -> None:
        step_idx = len(self._speaker_collected_embs)
        total = len(self._SPEAKER_WIZARD_PHRASES)
        phrase = self._SPEAKER_WIZARD_PHRASES[min(step_idx, total - 1)]
        self.speaker_wizard_step_label.setText(
            f"Шаг {step_idx + 1} из {total} · Скажите естественно (~3 с): «{phrase}»"
        )
        self.speaker_wizard_progress.setRange(0, total * 100)
        self.speaker_wizard_progress.setValue(step_idx * 100)
        self.btn_speaker_record.setEnabled(not self._speaker_recording_busy)
        self.btn_speaker_record.setText(f"Записать фразу {step_idx + 1} из {total} (~3 с)")

    def cancel_speaker_wizard(self) -> None:
        if self._speaker_record_cancel is not None:
            self._speaker_record_cancel.set()
        self._speaker_record_run_id += 1
        self._speaker_recording_busy = False
        self._speaker_wizard_mode = ""
        self._speaker_append_profile_id = ""
        self._speaker_collected_embs.clear()
        self.speaker_wizard_frame.hide()
        self._restore_standby_after_speaker_capture()
        self.sync_speaker_passport_ui(keep_status=True)

    def _restore_standby_after_speaker_capture(self) -> None:
        if self._speaker_was_standby:
            self._speaker_was_standby = False
            d = self.desktop
            if not d.standby and not d.exiting and not d.host.closed:
                try:
                    d.toggle_standby()
                except Exception:
                    pass

    def _extract_speaker_emb_from_pcm16(self, pcm_bytes: bytes) -> tuple[tuple[float, ...] | None, str]:
        try:
            stt_eng = self.desktop.speech.local_stt_engine()
            emb = stt_eng.extract_speaker_embedding_pcm16(pcm_bytes, min_voiced_s=0.30, timeout_s=8.0)
            if emb is None:
                return None, "В записи слишком тихо или мало речи. Произнесите фразу чётче (~3 с)."
            return emb, ""
        except Exception as exc:
            return None, f"Не удалось извлечь голосовой отпечаток: {exc}"

    def record_speaker_step_from_pcm(self, pcm_bytes: bytes) -> bool:
        """Process one enrollment / +Sample step deterministically from a 16 kHz PCM16 buffer."""
        if not self._speaker_wizard_mode:
            return False
        emb, err = self._extract_speaker_emb_from_pcm16(pcm_bytes)
        if emb is None:
            self._set_speaker_status(err, is_warn=True)
            return False
        return self._consume_captured_speaker_embedding(emb)

    def trigger_speaker_record_step(self) -> None:
        if self._speaker_recording_busy or not self._speaker_wizard_mode:
            return
        if self._speaker_wizard_mode == "enroll":
            from skynet.nlu.speaker_id_v2 import sanitize_speaker_name

            nm = sanitize_speaker_name(self.speaker_name_edit.text())
            if not nm:
                self._set_speaker_status("Введите имя профиля перед записью голоса.", is_warn=True)
                self.speaker_name_edit.setFocus()
                return

        inj = self._speaker_pcm_injector
        if inj is not None:
            idx = self._speaker_injector_calls
            self._speaker_injector_calls += 1
            if callable(inj):
                pcm = inj(idx)
            elif isinstance(inj, (list, tuple)):
                pcm = inj[min(idx, len(inj) - 1)] if inj else b""
            else:
                pcm = bytes(inj)
            self.record_speaker_step_from_pcm(bytes(pcm))
            return

        # Real live microphone capture (~3.0 s, 16 kHz mono int16, 0.0 MiB VRAM CPU ONNX extraction)
        d = self.desktop
        if d.standby:
            self._speaker_was_standby = True
            d.end_listening()
            d.pause_audio_for_lock(join_timeout=1.5)
        elif d.worker is not None:
            self._set_speaker_status("Дождитесь завершения активного аудиопотока перед записью образца.", is_warn=True)
            return

        self._speaker_record_run_id += 1
        run_id = self._speaker_record_run_id
        cancel_ev = threading.Event()
        self._speaker_record_cancel = cancel_ev
        self._speaker_recording_busy = True
        self.btn_speaker_record.setEnabled(False)
        self.btn_speaker_record.setText("Слушаю микрофон…")
        self.speaker_name_edit.setEnabled(False)
        self.speaker_role_combo.setEnabled(False)
        dev_name = str(self.microphones.currentData() or "")

        def _capture_worker() -> None:
            import sounddevice as sd
            from skynet.sound import input_binding

            try:
                dev_idx, _label = input_binding(dev_name)
                sr = 16000
                block_frames = 800  # 50 ms
                total_blocks = 60   # 3.0 s
                buf = bytearray()
                with sd.RawInputStream(
                    samplerate=sr,
                    blocksize=block_frames,
                    device=dev_idx,
                    channels=1,
                    dtype="int16",
                ) as stream:
                    for b_i in range(total_blocks):
                        if cancel_ev.is_set():
                            return
                        data, _overflow = stream.read(block_frames)
                        buf.extend(bytes(data))
                        pct = int(round(((b_i + 1) / total_blocks) * 100))
                        self._speaker_bridge.progress.emit(run_id, pct)
                if cancel_ev.is_set():
                    return
                emb, err = self._extract_speaker_emb_from_pcm16(bytes(buf))
                if not cancel_ev.is_set():
                    self._speaker_bridge.finished.emit(run_id, emb, err)
            except Exception as exc:
                if not cancel_ev.is_set():
                    self._speaker_bridge.finished.emit(run_id, None, f"Ошибка записи микрофона: {exc}")

        t = threading.Thread(target=_capture_worker, name=f"skynet-spk-rec-{run_id}", daemon=True)
        t.start()

    def _on_speaker_capture_progress(self, run_id: int, pct: int) -> None:
        if run_id != self._speaker_record_run_id or not self._speaker_recording_busy:
            return
        if self._speaker_wizard_mode == "enroll":
            base = len(self._speaker_collected_embs) * 100
            self.speaker_wizard_progress.setValue(min(300, base + max(0, min(100, pct))))
        else:
            self.speaker_wizard_progress.setValue(max(0, min(100, pct)))

    def _on_speaker_capture_finished(self, run_id: int, emb_obj, err_text: str) -> None:
        if run_id != self._speaker_record_run_id:
            return
        self._speaker_recording_busy = False
        self.speaker_name_edit.setEnabled(True)
        self.speaker_role_combo.setEnabled(True)
        if emb_obj is None:
            self._set_speaker_status(err_text or "Не удалось записать образец голоса.", is_warn=True)
            if self._speaker_wizard_mode == "enroll":
                self._update_speaker_wizard_step_ui()
            elif self._speaker_wizard_mode == "append":
                self.speaker_wizard_progress.setValue(0)
                self.btn_speaker_record.setEnabled(True)
                self.btn_speaker_record.setText("Записать образец (~3 с)")
            return
        self._consume_captured_speaker_embedding(tuple(emb_obj))

    def _consume_captured_speaker_embedding(self, emb: tuple[float, ...]) -> bool:
        store = self._speaker_store()
        if store is None:
            return False
        if self._speaker_wizard_mode == "append":
            prof, err = store.append_sample(self._speaker_append_profile_id, emb)
            self._speaker_wizard_mode = ""
            self._speaker_append_profile_id = ""
            self.speaker_wizard_frame.hide()
            self._restore_standby_after_speaker_capture()
            if prof is None:
                self._set_speaker_status(err, is_warn=True)
                self.sync_speaker_passport_ui(keep_status=True)
                return False
            self._set_speaker_status(
                f"Добавлен новый образец для «{prof.name}» (всего образцов: {prof.sample_count})."
            )
            self.sync_speaker_passport_ui(keep_status=True)
            return True

        # 3-step enrollment mode
        self._speaker_collected_embs.append(emb)
        if len(self._speaker_collected_embs) < len(self._SPEAKER_WIZARD_PHRASES):
            self._set_speaker_status(
                f"Фраза {len(self._speaker_collected_embs)} из {len(self._SPEAKER_WIZARD_PHRASES)} записана."
            )
            self._update_speaker_wizard_step_ui()
            return True

        name_val = self.speaker_name_edit.text().strip()
        role_val = str(self.speaker_role_combo.currentData() or "owner")
        was_first = len(store.profiles) == 0
        prof, err = store.add_profile(name_val, role_val, self._speaker_collected_embs)
        self._speaker_wizard_mode = ""
        self._speaker_collected_embs.clear()
        self.speaker_wizard_frame.hide()
        self._restore_standby_after_speaker_capture()
        if prof is None:
            self._set_speaker_status(err, is_warn=True)
            self.sync_speaker_passport_ui(keep_status=True)
            return False
        if was_first and prof.role == "owner" and not store.enabled:
            store.set_enabled(True)
        self._set_speaker_status(
            f"Голос «{prof.name}» ({prof.role_label_ru}, образцов: {prof.sample_count}) сохранён."
        )
        self.sync_speaker_passport_ui(keep_status=True)
        return True


class LabUpdatePanel(QFrame):
    """Non-blocking Lab channel update, Ed25519/SHA-256 verification, and supervisor slot rollback panel."""

    check_finished = Signal(int, bool, object, str)
    download_progress = Signal(int, int)
    download_finished = Signal(int, bool, object, str)
    supervisor_refused = Signal(str)

    def __init__(self, desktop, parent=None, *, client_factory=None, auto_confirm: bool = False):
        super().__init__(parent)
        self.desktop = desktop
        self.client_factory = client_factory
        self.auto_confirm = bool(auto_confirm)
        self.offered_release = None
        self.verified_release = None
        self.verified_path: Path | None = None
        self._job: threading.Thread | None = None
        self._job_kind: str | None = None
        self._active_client = None
        self._job_seq = 0
        self._waiting_supervisor = False
        self._pending_rollback = False

        self.setObjectName("PanelCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        cap = QLabel("ОБНОВЛЕНИЯ И ОТКАТ · КАНАЛ LAB", self)
        cap.setObjectName("SectionCap")
        cap.setWordWrap(True)
        cap.setMinimumWidth(0)
        lay.addWidget(cap)

        self.meta_label = QLabel("", self)
        self.meta_label.setTextFormat(Qt.PlainText)
        self.meta_label.setWordWrap(True)
        self.meta_label.setMinimumWidth(0)
        self.meta_label.setStyleSheet("color:#dcebe8;font-size:12px;")
        lay.addWidget(self.meta_label)

        ep_box = QVBoxLayout()
        ep_box.setContentsMargins(0, 2, 0, 2)
        ep_box.setSpacing(6)
        ep_lbl = QLabel("Источник обновлений (локальный или HTTPS devtunnel):", self)
        ep_lbl.setObjectName("MutedNote")
        ep_lbl.setWordWrap(True)
        ep_lbl.setMinimumWidth(0)
        self.endpoint_edit = QLineEdit(self)
        self.endpoint_edit.setPlaceholderText(
            "http://127.0.0.1:38742 (локально) или https://<туннель>.devtunnels.ms"
        )
        self.endpoint_edit.setClearButtonEnabled(True)
        self.endpoint_edit.setMinimumWidth(0)
        self.endpoint_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        ep_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_save_endpoint = QPushButton("Сохранить источник", self)
        self.btn_reset_endpoint = QPushButton("Сбросить на локальный", self)
        ep_btns.addWidget(self.btn_save_endpoint)
        ep_btns.addWidget(self.btn_reset_endpoint)
        ep_box.addWidget(ep_lbl)
        ep_box.addWidget(self.endpoint_edit)
        ep_box.addLayout(ep_btns)
        lay.addLayout(ep_box)

        self.notice_label = QLabel("", self)
        self.notice_label.setTextFormat(Qt.PlainText)
        self.notice_label.setWordWrap(True)
        self.notice_label.setMinimumWidth(0)
        self.notice_label.setStyleSheet(
            "background-color: rgba(240, 179, 71, 34); border: 1px solid rgba(245, 179, 66, 130); "
            "border-radius: 7px; padding: 4px 8px; color: #ffe3a8; font-size: 11.5px;"
        )
        self.notice_label.hide()
        lay.addWidget(self.notice_label)

        self.status_label = QLabel(
            "Нажмите «Проверить обновления» для запроса подписанного манифеста канала Lab.",
            self,
        )
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(0)
        self.status_label.setStyleSheet("color:#9ef5e6;font-size:12px;")
        lay.addWidget(self.status_label)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(16)
        self.progress_bar.setStyleSheet(
            "QProgressBar {background:#080e15;border:1px solid rgba(136,196,188,68);border-radius:6px;text-align:center;color:#eaf4f2;font-size:10.5px;}"
            "QProgressBar::chunk {background-color:#26b8a0;border-radius:5px;}"
        )
        self.progress_bar.hide()
        lay.addWidget(self.progress_bar)

        btn_row = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_check = QPushButton("Проверить обновления", self)
        self.btn_download = QPushButton("Скачать и проверить", self)
        self.btn_download.setObjectName("PrimaryBtn")
        self.btn_cancel = QPushButton("Отмена", self)
        self.btn_install = QPushButton("Установить и перезапустить", self)
        self.btn_install.setObjectName("ApproveBtn")
        self.btn_rollback = QPushButton("Откатить на предыдущую версию", self)
        self.btn_rollback.setObjectName("DangerBtn")
        btn_row.addWidget(self.btn_check)
        btn_row.addWidget(self.btn_download)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_install)
        btn_row.addWidget(self.btn_rollback)
        lay.addLayout(btn_row)

        # Inline confirmation bar (zero modals)
        self.confirm_bar = QFrame(self)
        self.confirm_bar.setObjectName("DecisionCard")
        cbl = QVBoxLayout(self.confirm_bar)
        cbl.setContentsMargins(10, 7, 10, 7)
        cbl.setSpacing(6)
        self.confirm_label = QLabel("", self.confirm_bar)
        self.confirm_label.setTextFormat(Qt.PlainText)
        self.confirm_label.setWordWrap(True)
        self.confirm_label.setMinimumWidth(0)
        self.confirm_label.setStyleSheet("color:#ffe3a8;font-weight:600;font-size:12px;")
        cb_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_confirm_apply = QPushButton("Подтвердить и перезапустить", self.confirm_bar)
        self.btn_confirm_apply.setObjectName("ApproveBtn")
        self.btn_confirm_cancel = QPushButton("Отмена", self.confirm_bar)
        self.btn_confirm_apply.clicked.connect(self._on_confirm_apply)
        self.btn_confirm_cancel.clicked.connect(self._on_confirm_cancel)
        cb_btns.addWidget(self.btn_confirm_apply)
        cb_btns.addWidget(self.btn_confirm_cancel)
        cbl.addWidget(self.confirm_label)
        cbl.addLayout(cb_btns)
        self.confirm_bar.hide()
        lay.addWidget(self.confirm_bar)

        self._link_timer = QTimer(self)
        self._link_timer.setInterval(250)
        self._link_timer.timeout.connect(self.poll_supervisor)

        self.check_finished.connect(self._on_check_finished)
        self.download_progress.connect(self._on_download_progress)
        self.download_finished.connect(self._on_download_finished)

        self.btn_check.clicked.connect(self.start_check)
        self.btn_download.clicked.connect(self.start_download)
        self.btn_cancel.clicked.connect(self.cancel_active)
        self.btn_install.clicked.connect(lambda: self.confirm_and_apply(rollback=False))
        self.btn_rollback.clicked.connect(lambda: self.confirm_and_apply(rollback=True))
        self.btn_save_endpoint.clicked.connect(self.save_endpoint)
        self.btn_reset_endpoint.clicked.connect(self.reset_endpoint)
        self.endpoint_edit.returnPressed.connect(self.save_endpoint)
        self.refresh_context()
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    @property
    def job(self) -> threading.Thread | None:
        return self._job

    def set_client_factory(self, factory) -> None:
        self.client_factory = factory

    def _lab_meta(self):
        try:
            from skynet import lab_release, lab_updates

            return (
                str(lab_release.VERSION),
                str(lab_release.CHANNEL),
                int(lab_release.PORT),
                lab_updates.numeric_version,
            )
        except ImportError:
            return (
                LAB_RELEASE_VERSION,
                "lab",
                38742,
                lambda v: tuple(int(p) for p in str(v).split(".") if p.isdigit()),
            )

    def _endpoint_profile(self) -> Path:
        profile_dir = getattr(self.desktop, "lab_outer_profile", None) or self.desktop.host.profile.path
        return Path(profile_dir)

    def _active_endpoint(self) -> tuple[str | None, str]:
        _ver, ch, port, _num = self._lab_meta()
        try:
            from skynet import lab_updates

            ep = lab_updates.load_saved_update_endpoint(
                self._endpoint_profile(),
                channel=ch,
                default_port=port,
            )
            return ep, lab_updates.format_update_endpoint_label(ep, default_port=port)
        except Exception:
            return None, f"127.0.0.1:{port}"

    def _make_client(self):
        if callable(self.client_factory):
            return self.client_factory()
        from skynet import lab_updates

        profile_dir = self._endpoint_profile()
        install_dir = getattr(self.desktop, "lab_install_dir", None) or Path(sys.executable).parent
        return lab_updates.Client(channel="lab", profile=profile_dir, install=Path(install_dir))

    def save_endpoint(self) -> bool:
        if self._job is not None or self._waiting_supervisor:
            self.status_label.setText("Дождитесь завершения текущей операции обновления.")
            return False
        _ver, ch, port, _num = self._lab_meta()
        try:
            from skynet import lab_updates

            saved = lab_updates.save_update_endpoint(
                self._endpoint_profile(),
                self.endpoint_edit.text(),
                channel=ch,
                default_port=port,
            )
        except Exception as exc:
            self.status_label.setText(f"Недопустимый источник обновлений: {exc}")
            return False
        self.offered_release = None
        self.verified_release = None
        self.verified_path = None
        self.confirm_bar.hide()
        self.progress_bar.hide()
        self.endpoint_edit.setText(saved or "")
        self.refresh_context()
        if saved:
            self.status_label.setText(f"Источник обновлений сохранён: {saved}")
        else:
            self.status_label.setText(f"Установлен локальный источник обновлений (127.0.0.1:{port}).")
        return True

    def reset_endpoint(self) -> bool:
        if self._job is not None or self._waiting_supervisor:
            self.status_label.setText("Дождитесь завершения текущей операции обновления.")
            return False
        _ver, ch, port, _num = self._lab_meta()
        try:
            from skynet import lab_updates

            lab_updates.save_update_endpoint(
                self._endpoint_profile(),
                None,
                channel=ch,
                default_port=port,
            )
        except Exception as exc:
            self.status_label.setText(f"Не удалось сбросить источник обновлений: {exc}")
            return False
        self.offered_release = None
        self.verified_release = None
        self.verified_path = None
        self.confirm_bar.hide()
        self.progress_bar.hide()
        self.endpoint_edit.clear()
        self.refresh_context()
        self.status_label.setText(f"Восстановлен локальный источник обновлений (127.0.0.1:{port}).")
        return True

    def _read_link_info(self) -> dict:
        link = getattr(self.desktop, "lab_link", None)
        if link is None or not hasattr(link, "read_info"):
            return {"rollback": False, "notice": ""}
        try:
            info = link.read_info()
            return info if isinstance(info, dict) else {"rollback": False, "notice": ""}
        except Exception:
            return {"rollback": False, "notice": ""}

    def refresh_context(self) -> None:
        ver, _ch, _port, _num = self._lab_meta()
        saved_ep, source_label = self._active_endpoint()
        if not self.endpoint_edit.hasFocus():
            self.endpoint_edit.setText(saved_ep or "")
        has_link = getattr(self.desktop, "lab_link", None) is not None
        mode_txt = (
            "Установленный слот Lab"
            if has_link
            else "Стендовый / автономный режим (управление слотами через sv.py)"
        )
        self.meta_label.setText(
            f"Текущая версия: {ver}  ·  Канал: Lab · {source_label}  ·  Режим: {mode_txt}"
        )
        info = self._read_link_info()
        notice = str(info.get("notice") or "").strip()
        self.notice_label.setText(f"Уведомление супервизора: {notice}" if notice else "")
        self.notice_label.setVisible(bool(notice))
        self._sync_buttons(info)

    def _sync_buttons(self, info: dict | None = None) -> None:
        if info is None:
            info = self._read_link_info()
        link = getattr(self.desktop, "lab_link", None)
        busy_job = self._job is not None
        waiting = self._waiting_supervisor or bool(link is not None and getattr(link, "waiting", False))

        self.endpoint_edit.setEnabled(not busy_job and not waiting)
        self.btn_save_endpoint.setEnabled(not busy_job and not waiting)
        self.btn_reset_endpoint.setEnabled(not busy_job and not waiting)

        self.btn_check.setEnabled(not busy_job and not waiting)
        self.btn_download.setEnabled(
            not busy_job and not waiting and self.offered_release is not None and self.verified_path is None
        )
        self.btn_cancel.setVisible(busy_job)
        self.btn_cancel.setEnabled(busy_job and self._active_client is not None)

        can_install = link is not None and self.verified_release is not None and self.verified_path is not None
        self.btn_install.setVisible(link is not None and self.verified_path is not None)
        self.btn_install.setEnabled(can_install and not busy_job and not waiting)

        can_rollback = link is not None and bool(info.get("rollback"))
        self.btn_rollback.setVisible(can_rollback)
        self.btn_rollback.setEnabled(can_rollback and not busy_job and not waiting)

    def start_check(self) -> None:
        if self._job is not None or self._waiting_supervisor:
            return
        try:
            client = self._make_client()
        except Exception as exc:
            self.status_label.setText(f"Клиент обновлений недоступен: {exc}")
            return
        self.offered_release = None
        self.verified_release = None
        self.verified_path = None
        self.confirm_bar.hide()
        self.progress_bar.hide()
        self._job_seq += 1
        run_id = self._job_seq
        self._active_client = client
        self._job_kind = "check"
        self.status_label.setText("Проверяю подписанный манифест канала Lab…")

        def _worker() -> None:
            try:
                rel = client.check()
                self.check_finished.emit(run_id, True, rel, "")
            except Exception as exc:
                self.check_finished.emit(run_id, False, None, str(exc) or type(exc).__name__)

        self._job = threading.Thread(target=_worker, daemon=True)
        self._sync_buttons()
        self._job.start()

    def _on_check_finished(self, run_id: int, ok: bool, rel, err_text: str) -> None:
        if self._job is not None:
            self._job.join(timeout=2.0)
        if run_id != self._job_seq:
            return
        client = self._active_client
        self._job = None
        self._job_kind = None
        self._active_client = None
        from skynet.voice import trace_log

        if not ok or rel is None:
            stopped = bool(client is not None and getattr(client, "stopped", None) is not None and client.stopped.is_set())
            self.status_label.setText(
                "Проверка обновлений отменена."
                if stopped
                else f"Не удалось проверить обновления: {err_text}"
            )
            trace_log(
                "[ОБНОВЛЕНИЯ LAB]",
                "проверка обновлений отменена"
                if stopped
                else f"ошибка проверки обновлений: {err_text}",
            )
            self._sync_buttons()
            return
        cur_ver, _ch, _port, num_ver = self._lab_meta()
        if num_ver(rel.version) > num_ver(cur_ver):
            self.offered_release = rel
            mib = rel.size / (1024 * 1024)
            self.status_label.setText(
                f"Доступна новая версия {rel.version} · {mib:.2f} МиБ · SHA-256: {rel.digest[:16]}…"
            )
            trace_log(
                "[ОБНОВЛЕНИЯ LAB]",
                f"найдена новая версия {rel.version} ({mib:.2f} МиБ, sha256={rel.digest[:16]}…)",
            )
        else:
            self.offered_release = None
            self.status_label.setText(f"Установлена актуальная версия {cur_ver}.")
            trace_log("[ОБНОВЛЕНИЯ LAB]", f"установлена актуальная версия {cur_ver}")
        self._sync_buttons()

    def start_download(self) -> None:
        if self._job is not None or self._waiting_supervisor or self.offered_release is None:
            return
        try:
            client = self._make_client()
        except Exception as exc:
            self.status_label.setText(f"Клиент обновлений недоступен: {exc}")
            return
        offered = self.offered_release
        self.verified_release = None
        self.verified_path = None
        self.confirm_bar.hide()
        self._job_seq += 1
        run_id = self._job_seq
        self._active_client = client
        self._job_kind = "download"
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status_label.setText(f"Скачивание и проверка пакета {offered.version}…")

        def _worker() -> None:
            last_pct = [-1]

            def _progress(done, total=None) -> None:
                pct = int(done * 100 // max(1, total)) if total is not None else int(done)
                pct = min(100, max(0, pct))
                if pct != last_pct[0]:
                    last_pct[0] = pct
                    self.download_progress.emit(run_id, pct)

            try:
                pkg = client.download(offered, _progress)
                self.download_finished.emit(run_id, True, pkg, "")
            except Exception as exc:
                self.download_finished.emit(run_id, False, None, str(exc) or type(exc).__name__)

        self._job = threading.Thread(target=_worker, daemon=True)
        self._sync_buttons()
        self._job.start()

    def _on_download_progress(self, run_id: int, pct: int) -> None:
        if run_id == self._job_seq:
            self.progress_bar.setValue(pct)

    def _on_download_finished(self, run_id: int, ok: bool, pkg_path, err_text: str) -> None:
        if self._job is not None:
            self._job.join(timeout=2.0)
        if run_id != self._job_seq:
            return
        client = self._active_client
        self._job = None
        self._job_kind = None
        self._active_client = None
        from skynet.voice import trace_log

        if not ok or pkg_path is None:
            self.progress_bar.hide()
            stopped = bool(client is not None and getattr(client, "stopped", None) is not None and client.stopped.is_set())
            self.status_label.setText(
                "Скачивание пакета отменено."
                if stopped
                else f"Не удалось скачать или проверить пакет: {err_text}"
            )
            trace_log(
                "[ОБНОВЛЕНИЯ LAB]",
                "скачивание пакета отменено"
                if stopped
                else f"ошибка скачивания пакета: {err_text}",
            )
            self._sync_buttons()
            return
        p = Path(pkg_path)
        self.verified_release = self.offered_release
        self.verified_path = p
        self.progress_bar.setValue(100)
        rel_sz = int(getattr(self.verified_release, "size", 0))
        file_sz = p.stat().st_size if p.is_file() else 0
        sz = rel_sz if rel_sz > file_sz else file_sz
        mib = sz / (1024 * 1024)
        tr_mode = str(getattr(client, "last_transfer_mode", "") or "")
        pkg_kind = "дельта-пакет" if tr_mode == "delta" else "полный пакет"
        trace_log(
            "[ОБНОВЛЕНИЯ LAB]",
            f"скачан и проверен {pkg_kind} {self.verified_release.version} ({mib:.2f} МиБ, sha256={self.verified_release.digest[:16]}…)",
        )
        tail = (
            " Готово к установке через супервизор Lab."
            if getattr(self.desktop, "lab_link", None) is not None
            else " В стендовом режиме переключение слотов выполняется через sv.py."
        )
        self.status_label.setText(
            f"Пакет {self.verified_release.version} проверен (Ed25519 + SHA-256) · {mib:.2f} МиБ · {p}.{tail}"
        )
        self._sync_buttons()

    def cancel_active(self) -> None:
        self.confirm_bar.hide()
        if self._active_client is not None and hasattr(self._active_client, "stop"):
            self._active_client.stop()
            self.btn_cancel.setEnabled(False)
            self.status_label.setText("Останавливаю загрузку…")

    def _on_confirm_apply(self) -> None:
        rollback = self._pending_rollback
        self.confirm_bar.hide()
        self.confirm_and_apply(rollback=rollback, skip_confirm=True)

    def _on_confirm_cancel(self) -> None:
        self.confirm_bar.hide()
        self.status_label.setText("Переключение версии отменено владельцем.")

    def confirm_and_apply(self, *, rollback: bool = False, skip_confirm: bool = False) -> bool:
        link = getattr(self.desktop, "lab_link", None)
        if link is None:
            self.status_label.setText(
                "Переключение слотов доступно только в установленном режиме Lab (на стенде используйте sv.py)."
            )
            return False
        if self._job is not None or self._waiting_supervisor or getattr(link, "waiting", False):
            self.status_label.setText("Дождитесь завершения текущей операции обновления.")
            return False
        info = self._read_link_info()
        if rollback:
            if not info.get("rollback"):
                self.status_label.setText("Предыдущая версия для отката недоступна.")
                self._sync_buttons(info)
                return False
        else:
            if self.verified_release is None or self.verified_path is None:
                self.status_label.setText("Сначала скачайте и проверьте пакет обновления.")
                return False

        busy = _preflight_busy_reason(self.desktop)
        if busy:
            self.status_label.setText(busy)
            return False

        if not (self.auto_confirm or skip_confirm):
            self._pending_rollback = bool(rollback)
            if rollback:
                prompt = "Откатить SkynetVS на предыдущую установленную версию и перезапустить помощника?"
            else:
                ver = self.verified_release.version
                dig = self.verified_release.digest[:16]
                prompt = f"Установить проверенную версию {ver} (SHA-256: {dig}…) и перезапустить SkynetVS?"
            self.confirm_label.setText(prompt)
            self.confirm_bar.show()
            self.status_label.setText("Подтвердите или отмените переключение версии на панели ниже.")
            return False

        from skynet.voice import trace_log

        self.confirm_bar.hide()
        try:
            if rollback:
                link.send("rollback", None)
                trace_log("[ОБНОВЛЕНИЯ LAB]", "запрос отката на предыдущий слот передан супервизору Lab")
            else:
                link.send("install", self.verified_release.digest)
                trace_log(
                    "[ОБНОВЛЕНИЯ LAB]",
                    f"запрос установки версии {self.verified_release.version} (sha256={self.verified_release.digest[:16]}…) передан супервизору Lab",
                )
        except Exception as exc:
            self.status_label.setText(f"Не удалось передать запрос супервизору Lab: {exc}")
            trace_log("[ОБНОВЛЕНИЯ LAB]", f"ошибка передачи запроса супервизору Lab: {exc}")
            return False

        self._waiting_supervisor = True
        self.status_label.setText(
            "Запрос передан супервизору Lab. Ожидание проверки слота и перезапуска…"
        )
        self._sync_buttons(info)
        if not self._link_timer.isActive():
            self._link_timer.start()
        return True

    def poll_supervisor(self) -> None:
        info = self._read_link_info()
        notice = str(info.get("notice") or "").strip()
        self.notice_label.setText(f"Уведомление супервизора: {notice}" if notice else "")
        self.notice_label.setVisible(bool(notice))
        link = getattr(self.desktop, "lab_link", None)
        if link is not None and hasattr(link, "receive"):
            try:
                reply = link.receive()
            except Exception:
                reply = None
            if reply is not None:
                from skynet.voice import trace_log

                reply_txt = str(reply).strip()
                self._waiting_supervisor = False
                self._link_timer.stop()
                self.status_label.setText(f"Отказ супервизора Lab: {reply_txt}")
                trace_log("[ОБНОВЛЕНИЯ LAB]", f"отказ супервизора Lab: {reply_txt}")
                self.supervisor_refused.emit(reply_txt)
        self._sync_buttons(info)

    def shutdown(self) -> None:
        self.confirm_bar.hide()
        self._link_timer.stop()
        self._job_seq += 1
        if self._active_client is not None and hasattr(self._active_client, "stop"):
            try:
                self._active_client.stop()
            except Exception:
                pass
        if self._job is not None:
            self._job.join(timeout=3.0)
            self._job = None
        self._active_client = None
        self._job_kind = None


_DIAGNOSTIC_SKILL_LABELS: dict[str, str] = {
    "DICTATION_MODE_ON": "Включение диктовки",
    "DICTATION_MODE_OFF": "Выключение диктовки",
    "VOLUME_UP": "Повышение громкости",
    "VOLUME_DOWN": "Понижение громкости",
    "SET_VOLUME": "Установка громкости",
    "MUTE": "Выключение звука",
    "UNMUTE": "Включение звука",
    "AUDIO_OUTPUT_TOGGLE": "Переключение аудиовыхода",
    "AUDIO_OUTPUT_HEADPHONES": "Переключение на наушники",
    "AUDIO_OUTPUT_SPEAKERS": "Переключение на колонки",
    "MUSIC_PLAY": "Воспроизведение медиа",
    "MUSIC_PAUSE": "Пауза медиа",
    "MUSIC_NEXT": "Следующий трек или видео",
    "MUSIC_PREV": "Предыдущий трек или видео",
    "MUSIC_RESTART": "Перемотка в начало",
    "APPEND_DRAFT": "Вставка текста",
    "PRESS_ENTER": "Перенос строки",
    "PRESS_TAB": "Вставка табуляции",
    "PRESS_BACKSPACE": "Удаление символа",
    "OPEN_SETTINGS": "Открытие параметров Windows",
    "OPEN_FOLDER": "Открытие папки",
    "OPEN_URL": "Открытие сайта",
    "SEARCH_WEB": "Поиск в интернете",
    "SEARCH_YOUTUBE": "Поиск на YouTube",
    "START_SCREEN_RECORDING": "Запись экрана",
    "START_AUDIO_RECORDING": "Запись звука",
    "STOP_RECORDING": "Остановка записи",
    "EXPORT_RECORDING": "Сохранение копии записи",
    "START_LEARNING": "Открытие раздела обучения",
    "OPEN_DEVELOPER_TASK": "Режим разработки",
    "EXIT_SKYNETVS": "Завершение работы помощника",
    "RESTART_SKYNETVS": "Перезапуск помощника",
    "STOP_LISTEN": "Остановка прослушивания",
    "STOP_TALKING": "Остановка озвучивания",
    "OPEN_APP": "Запуск приложения",
    "CLOSE_APP": "Закрытие приложения",
    "CLOSE_ACTIVE_WINDOW": "Закрытие активного окна",
    "SCREENSHOT": "Снимок экрана",
    "WEATHER": "Запрос погоды",
    "LOCK_SCREEN": "Блокировка экрана",
    "EMPTY_RECYCLE_BIN": "Очистка корзины",
    "OPEN_TASK_MANAGER": "Открытие Диспетчера задач",
    "SHOW_IP": "Проверка IP-адреса",
    "CREATE_REMINDER": "Создание напоминания",
    "CANCEL_REMINDER": "Отмена напоминания",
    "SET_TIMER": "Установка таймера",
    "CANCEL_TIMER": "Отмена таймера",
    "SYSTEM_STATUS": "Проверка состояния системы",
    "ACTIVE_WINDOW_INFO": "Проверка активного окна",
    "RECORDING_MENTION": "Упоминание записи",
}


def _diagnostic_skill_label(skill: str) -> str:
    return _DIAGNOSTIC_SKILL_LABELS.get(str(skill or ""), "Операция Windows")


class DiagnosticsPage(QWidget):
    """Real VoiceState readout, live mic level meter, Lab updates/rollback, Host.health(), and inline dispute review."""

    switch_to_classic_requested = Signal()
    open_import_wizard_requested = Signal()

    def __init__(self, desktop, orb_backend_fn: Callable[[], str], parent=None):
        super().__init__(parent)
        self.desktop = desktop
        self._orb_backend_fn = orb_backend_fn
        self._review_mode: str = ""
        self._review_proposal: dict | None = None
        self._review_uncertain_uid: str | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(scroll)
        body.setMinimumWidth(0)
        body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Голос и диагностика", body)
        title.setObjectName("PageTitle")
        title.setMinimumWidth(0)
        self.btn_refresh = QPushButton("Обновить", body)
        self.btn_review = QPushButton("Сверить спорную операцию", body)
        self.btn_review.setObjectName("PrimaryBtn")
        head.addWidget(title, 1)
        head.addWidget(self.btn_refresh)
        head.addWidget(self.btn_review)
        root.addLayout(head)

        # Inline Dispute Review Card (zero modals)
        self.review_card = QFrame(body)
        self.review_card.setObjectName("DecisionCard")
        rvl = QVBoxLayout(self.review_card)
        rvl.setContentsMargins(12, 10, 12, 10)
        rvl.setSpacing(7)
        self.review_title = QLabel("Сверка спорной операции", self.review_card)
        self.review_title.setTextFormat(Qt.PlainText)
        self.review_title.setWordWrap(True)
        self.review_title.setStyleSheet("color:#ffd27a;font-weight:600;font-size:12.5px;")
        self.review_body = QPlainTextEdit(self.review_card)
        self.review_body.setReadOnly(True)
        self.review_body.setMinimumHeight(90)
        self.review_body.setMaximumHeight(160)
        self.review_confirm_chk = _ThemedCheckBox("", self.review_card)
        rv_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_close_dispute = QPushButton("Закрыть спор без повтора", self.review_card)
        self.btn_close_dispute.setObjectName("ApproveBtn")
        self.btn_close_dispute.setEnabled(False)
        self.btn_cancel_dispute = QPushButton("Оставить блокировку", self.review_card)
        rv_btns.addWidget(self.btn_close_dispute)
        rv_btns.addWidget(self.btn_cancel_dispute)
        rvl.addWidget(self.review_title)
        rvl.addWidget(self.review_body)
        rvl.addWidget(self.review_confirm_chk)
        rvl.addLayout(rv_btns)
        self.review_card.hide()
        root.addWidget(self.review_card)

        meta_card, ml = _card(body, spacing=8)
        ml_cap = QLabel("СОСТОЯНИЕ ГОЛОСА И КОМПОНЕНТОВ", meta_card)
        ml_cap.setObjectName("SectionCap")
        ml_cap.setWordWrap(True)
        ml_cap.setMinimumWidth(0)
        self.voice_diag_label = QLabel("", meta_card)
        self.voice_diag_label.setWordWrap(True)
        self.voice_diag_label.setMinimumWidth(0)
        self.voice_diag_label.setTextFormat(Qt.PlainText)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(10)
        meter_lbl = QLabel("Уровень сигнала микрофона:", meta_card)
        meter_lbl.setObjectName("MutedNote")
        self.mic_meter = MicLevelMeter(meta_card, detailed=True)
        meter_row.addWidget(meter_lbl)
        meter_row.addWidget(self.mic_meter, 1)

        self.version_label = QLabel("", meta_card)
        self.version_label.setObjectName("MutedNote")
        self.version_label.setWordWrap(True)
        self.version_label.setMinimumWidth(0)
        self.version_label.setTextFormat(Qt.PlainText)
        ml.addWidget(ml_cap)
        ml.addWidget(self.voice_diag_label)
        ml.addLayout(meter_row)
        ml.addWidget(self.version_label)
        root.addWidget(meta_card)

        # Compact health summary card + expandable raw core dump spoiler
        h_card, hl = _card(body, spacing=8)
        hl_cap = QLabel("СОСТОЯНИЕ ПРОФИЛЯ, ЖУРНАЛОВ И ОПЕРАЦИЙ", h_card)
        hl_cap.setObjectName("SectionCap")
        hl_cap.setWordWrap(True)
        hl_cap.setMinimumWidth(0)
        self.health_note = QLabel("", h_card)
        self.health_note.setObjectName("MutedNote")
        self.health_note.setTextFormat(Qt.PlainText)
        self.health_note.setWordWrap(True)
        self.health_note.setMinimumWidth(0)
        h_act = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_clear_uncertain = QPushButton("Очистить уведомления", h_card)
        self.btn_clear_uncertain.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.btn_clear_uncertain.hide()
        self.btn_toggle_health_dump = QPushButton("Подробный технический отчёт ядра", h_card)
        self.btn_toggle_health_dump.setObjectName("QuickChip")
        self.btn_toggle_health_dump.setCheckable(True)
        self.btn_toggle_health_dump.setChecked(False)
        self.btn_toggle_health_dump.setIconSize(QSize(13, 13))
        self.btn_toggle_health_dump.setIcon(make_icon("chevron_right", 13, "#b5d1cc"))
        h_act.addWidget(self.btn_toggle_health_dump)
        h_act.addWidget(self.btn_clear_uncertain)
        self.health_view = QPlainTextEdit(h_card)
        self.health_view.setReadOnly(True)
        self.health_view.setMinimumHeight(140)
        self.health_view.hide()

        def _toggle_health_dump(checked: bool) -> None:
            self.health_view.setVisible(bool(checked))
            self.btn_toggle_health_dump.setIcon(
                make_icon("chevron_down" if checked else "chevron_right", 13, "#9af8e8" if checked else "#b5d1cc")
            )

        self.btn_toggle_health_dump.toggled.connect(_toggle_health_dump)
        hl.addWidget(hl_cap)
        hl.addWidget(self.health_note)
        hl.addLayout(h_act)
        hl.addWidget(self.health_view)
        root.addWidget(h_card)

        # Live Flight Recorder trace card elevated right under compact health summary
        trace_card, tl = _card(body, spacing=8)
        tl_cap = QLabel("ЖИВОЙ ЖУРНАЛ РЕЧИ, КОМАНД И ОЗВУЧКИ", trace_card)
        tl_cap.setObjectName("SectionCap")
        tl_cap.setWordWrap(True)
        tl_cap.setMinimumWidth(0)

        t_ctrl = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        day_lbl = QLabel("День:", trace_card)
        day_lbl.setObjectName("MutedNote")
        self.trace_day_combo = _WheelSafeComboBox(trace_card)
        self.trace_day_combo.setMinimumWidth(0)
        self.trace_day_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.trace_day_combo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.trace_day_combo.addItem("Сегодня (живой поток)", "")
        ret_lbl = QLabel("Хранение:", trace_card)
        ret_lbl.setObjectName("MutedNote")
        self.trace_retention_combo = _WheelSafeComboBox(trace_card)
        self.trace_retention_combo.setMinimumWidth(0)
        self.trace_retention_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.trace_retention_combo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.trace_retention_combo.addItem("Хранить 5 дней", 5)
        self.trace_retention_combo.addItem("Хранить 7 дней", 7)
        self.trace_retention_combo.addItem("Хранить 30 дней", 30)
        self.trace_retention_combo.setCurrentIndex(1)
        t_ctrl.addWidget(day_lbl)
        t_ctrl.addWidget(self.trace_day_combo)
        flt_lbl = QLabel("Фильтр:", trace_card)
        flt_lbl.setObjectName("MutedNote")
        self.btn_trace_filter_all = QPushButton("Все события", trace_card)
        self.btn_trace_filter_all.setCheckable(True)
        self.btn_trace_filter_all.setChecked(True)
        self.btn_trace_filter_perf = QPushButton("Быстродействие", trace_card)
        self.btn_trace_filter_perf.setCheckable(True)
        self.btn_trace_filter_actions = QPushButton("Действия Windows", trace_card)
        self.btn_trace_filter_actions.setCheckable(True)
        self.btn_trace_filter_system = QPushButton("Система и сбои", trace_card)
        self.btn_trace_filter_system.setCheckable(True)
        self.btn_trace_filter_seed = QPushButton("Обучение сети", trace_card)
        self.btn_trace_filter_seed.setCheckable(True)
        _flt_btn_qss = (
            "QPushButton { padding: 3px 9px; font-size: 11.5px; border-radius: 6px; "
            "border: 1px solid #264954; background: #102127; color: #b7d3d0; } "
            "QPushButton:checked { background: #1d4e56; border: 1px solid #3ec6c0; "
            "color: #ecfffd; font-weight: 600; }"
        )
        self._trace_filter_buttons: dict[str, QPushButton] = {
            "all": self.btn_trace_filter_all,
            "perf": self.btn_trace_filter_perf,
            "actions": self.btn_trace_filter_actions,
            "system": self.btn_trace_filter_system,
            "seed_training": self.btn_trace_filter_seed,
        }
        self._trace_filter_group = QButtonGroup(self)
        self._trace_filter_group.setExclusive(True)
        t_ctrl.addWidget(flt_lbl)
        for btn in self._trace_filter_buttons.values():
            btn.setStyleSheet(_flt_btn_qss)
            self._trace_filter_group.addButton(btn)
            t_ctrl.addWidget(btn)
        t_ctrl.addWidget(ret_lbl)
        t_ctrl.addWidget(self.trace_retention_combo)

        self.trace_view = QPlainTextEdit(trace_card)
        self.trace_view.setReadOnly(True)
        self.trace_view.setMinimumHeight(180)
        self.trace_view.setMaximumHeight(220)
        self.trace_view.setPlaceholderText("Здесь в реальном времени отображаются распознавание речи, разбор NLU, очередь команд и озвучка.")
        self.trace_view.setStyleSheet(
            "QPlainTextEdit { font-family: Consolas, 'Cascadia Mono', 'Courier New', monospace; "
            "font-size: 11px; background: #0c171b; color: #cfe6e2; border: 1px solid #1e3740; "
            "border-radius: 8px; padding: 6px; }"
        )
        t_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        self.btn_trace_copy = QPushButton("Скопировать лог", trace_card)
        self.btn_trace_open = QPushButton("Открыть файл лога", trace_card)
        self.btn_trace_clear = QPushButton("Очистить журнал", trace_card)
        t_btns.addWidget(self.btn_trace_copy)
        t_btns.addWidget(self.btn_trace_open)
        t_btns.addWidget(self.btn_trace_clear)
        self.trace_status_label = QLabel("", trace_card)
        self.trace_status_label.setObjectName("MutedNote")
        self.trace_status_label.setTextFormat(Qt.PlainText)
        self.trace_status_label.setWordWrap(True)
        self.trace_status_label.setMinimumWidth(0)
        tl.addWidget(tl_cap)
        tl.addLayout(t_ctrl)
        tl.addWidget(self.trace_view)
        tl.addLayout(t_btns)
        tl.addWidget(self.trace_status_label)
        root.addWidget(trace_card)

        self._updating_trace_controls: bool = False
        self._last_trace_seq: int = -1
        self._trace_timer = QTimer(self)
        self._trace_timer.setInterval(400)
        self._trace_timer.timeout.connect(self.refresh_trace)
        self.trace_day_combo.currentIndexChanged.connect(self._on_trace_day_changed)
        self.trace_retention_combo.currentIndexChanged.connect(self._on_trace_retention_changed)
        for btn in self._trace_filter_buttons.values():
            btn.toggled.connect(self._on_trace_filter_changed)
        self.btn_trace_copy.clicked.connect(self.copy_trace_log)
        self.btn_trace_open.clicked.connect(self.open_trace_log_file)
        self.btn_trace_clear.clicked.connect(self.clear_trace_log)

        self.update_panel = LabUpdatePanel(desktop, body)
        root.addWidget(self.update_panel)

        # Compact reserve card for debug fallback to Classic UI
        reserve_card, rl = _card(body, spacing=8)
        rl_cap = QLabel("РЕЗЕРВНЫЙ ИНТЕРФЕЙС ОТЛАДКИ", reserve_card)
        rl_cap.setObjectName("SectionCap")
        rl_cap.setWordWrap(True)
        rl_cap.setMinimumWidth(0)
        rl_note = QLabel(
            "Резервный переход в прежнее окно для диагностики и отладки без закрытия активного профиля.",
            reserve_card,
        )
        rl_note.setObjectName("MutedNote")
        rl_note.setWordWrap(True)
        rl_note.setMinimumWidth(0)
        self.btn_classic_ui = QPushButton("Переключиться в прежний интерфейс", reserve_card)
        self.btn_classic_ui.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.btn_classic_ui.clicked.connect(self.switch_to_classic_requested)
        self.btn_open_import_089 = QPushButton("Мастер импорта из 0.8.9…", reserve_card)
        self.btn_open_import_089.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.btn_open_import_089.clicked.connect(self.open_import_wizard_requested)
        res_btns = _CompactFlowLayout(h_spacing=8, v_spacing=6)
        res_btns.addWidget(self.btn_classic_ui)
        res_btns.addWidget(self.btn_open_import_089)
        rl.addWidget(rl_cap)
        rl.addWidget(rl_note)
        rl.addLayout(res_btns)
        root.addWidget(reserve_card)

        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_review.clicked.connect(self._run_review)
        self.btn_clear_uncertain.clicked.connect(self.clear_uncertain_notifications)
        self.review_confirm_chk.toggled.connect(self._on_review_chk_toggled)
        self.btn_close_dispute.clicked.connect(self._confirm_close_dispute)
        self.btn_cancel_dispute.clicked.connect(self._cancel_dispute_review)
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def _on_review_chk_toggled(self, checked: bool) -> None:
        if self._review_mode == "queue":
            self.btn_close_dispute.setEnabled(bool(checked))

    def _hide_review_card(self) -> None:
        self._review_mode = ""
        self._review_proposal = None
        self._review_uncertain_uid = None
        self.review_confirm_chk.setChecked(False)
        self.review_confirm_chk.show()
        self.btn_close_dispute.setText("Закрыть спор без повтора")
        self.btn_close_dispute.setEnabled(False)
        self.btn_cancel_dispute.setText("Оставить блокировку")
        self.review_card.hide()

    def update_from_state(self, state: UIState) -> None:
        vs: VoiceState = state.voice_state
        active_mic = vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT)
        self.mic_meter.set_reading(state.mic_level, state.mic_db, active=active_mic)
        warn = format_voice_warning(vs)
        lines = [
            f"Помощник (ядро): {CORE_LABELS[vs.core]} ({vs.core.value})",
            f"Микрофон (кольцо): {MIC_LABELS[vs.mic]} ({vs.mic.value})",
            f"Дежурство разрешено: {'да' if state.voice_allowed else 'нет'}",
            f"Неподтверждённое закрытие прежнего входа: {'да' if vs.input_release_unconfirmed else 'нет'}",
        ]
        if warn:
            lines.append(f"Предупреждение: {warn}")
        self.voice_diag_label.setText("\n".join(lines))
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        profile_name = self.desktop.host.profile.path.name if not self.desktop.host.closed else "закрыт"
        self.version_label.setText(
            f"{APP_VERSION}  ·  Профиль: {profile_name}  ·  Сфера: {self._orb_backend_fn()}  ·  "
            f"Python {py_ver}  ·  PySide6 {PYSIDE_VERSION}"
        )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_trace(force=True)
        if not self._trace_timer.isActive():
            self._trace_timer.start()

    def hideEvent(self, event) -> None:
        if self._trace_timer.isActive():
            self._trace_timer.stop()
        super().hideEvent(event)

    def shutdown_trace(self) -> None:
        if self._trace_timer.isActive():
            self._trace_timer.stop()

    def _trace_base_dir(self) -> Path | None:
        from skynet.profile import runtime_dir
        from skynet.voice import get_voice_trace

        path = get_voice_trace().log_path
        if path is not None:
            return path.parent
        if not self.desktop.host.closed:
            return runtime_dir(self.desktop.host.profile.path)
        return None

    def _selected_trace_day(self) -> str:
        return str(self.trace_day_combo.currentData() or "").strip()

    def trace_filter_mode(self) -> str:
        if self.btn_trace_filter_perf.isChecked():
            return "perf"
        if self.btn_trace_filter_actions.isChecked():
            return "actions"
        if self.btn_trace_filter_system.isChecked():
            return "system"
        if self.btn_trace_filter_seed.isChecked():
            return "seed_training"
        return "all"

    def set_trace_filter(self, mode: str) -> None:
        norm = str(mode or "all").strip().lower()
        target_btn = self._trace_filter_buttons.get(norm, self.btn_trace_filter_all)
        if not target_btn.isChecked():
            target_btn.setChecked(True)
        else:
            self._sync_trace_controls()
            self._render_selected_trace(force=True)

    def _on_trace_filter_changed(self, checked: bool = True) -> None:
        if self._updating_trace_controls or not checked:
            return
        self._sync_trace_controls()
        self._render_selected_trace(force=True)

    def _sync_trace_controls(self) -> None:
        from skynet.voice import get_voice_trace

        trace = get_voice_trace()
        base_dir = self._trace_base_dir()
        retention = trace.get_retention_days(base_dir=base_dir)
        cat = self.trace_filter_mode()
        if cat == "seed_training":
            from skynet.nlu.skynet_seed_v2 import list_seed_training_daily_logs

            daily_items = list_seed_training_daily_logs(base_dir=base_dir)
        else:
            daily_items = trace.list_daily_logs(base_dir=base_dir, category=cat)
        cur_day = self._selected_trace_day()
        avail_days = [d for d, _p in daily_items]
        if cur_day and cur_day not in avail_days:
            cur_day = ""

        self._updating_trace_controls = True
        try:
            self.trace_retention_combo.blockSignals(True)
            r_idx = self.trace_retention_combo.findData(retention)
            if r_idx >= 0:
                self.trace_retention_combo.setCurrentIndex(r_idx)
            self.trace_retention_combo.blockSignals(False)

            self.trace_day_combo.blockSignals(True)
            self.trace_day_combo.clear()
            self.trace_day_combo.addItem("Сегодня (живой поток)", "")
            for day_str in avail_days:
                self.trace_day_combo.addItem(day_str, day_str)
            d_idx = self.trace_day_combo.findData(cur_day)
            self.trace_day_combo.setCurrentIndex(d_idx if d_idx >= 0 else 0)
            self.trace_day_combo.blockSignals(False)
        finally:
            self._updating_trace_controls = False

    def _on_trace_day_changed(self, _index: int = 0) -> None:
        if self._updating_trace_controls:
            return
        self._render_selected_trace(force=True)

    def _on_trace_retention_changed(self, _index: int = 0) -> None:
        if self._updating_trace_controls:
            return
        from skynet.voice import get_voice_trace

        days = self.trace_retention_combo.currentData()
        if type(days) is not int:
            return
        base_dir = self._trace_base_dir()
        trace = get_voice_trace()
        try:
            saved_days = trace.set_retention_days(days, base_dir=base_dir)
        except (ValueError, OSError):
            self.trace_status_label.setText("Не удалось сохранить срок хранения логов.")
            return
        self._sync_trace_controls()
        self._render_selected_trace(force=True)
        self.trace_status_label.setText(f"Срок хранения логов: {saved_days} дн.")

    def _render_selected_trace(self, *, force: bool = False) -> None:
        from skynet.voice import get_voice_trace

        trace = get_voice_trace()
        sel_day = self._selected_trace_day()
        cat = self.trace_filter_mode()
        base_dir = self._trace_base_dir()
        if cat == "seed_training":
            from skynet.nlu.skynet_seed_v2 import (
                format_seed_training_log_text,
                get_seed_training_log_seq,
                read_seed_training_daily_log,
            )

            if sel_day:
                if not force:
                    return
                self.trace_view.setPlainText(
                    read_seed_training_daily_log(sel_day, tail_lines=400, base_dir=base_dir)
                )
                return
            seed_seq = get_seed_training_log_seq()
            if not force and getattr(self, "_last_seed_trace_seq", -1) == seed_seq:
                return
            self._last_seed_trace_seq = seed_seq
            sb = self.trace_view.verticalScrollBar()
            was_at_bottom = (sb.value() >= sb.maximum() - 4) if sb is not None else True
            prev_val = sb.value() if sb is not None else 0
            self.trace_view.setPlainText(format_seed_training_log_text(base_dir=base_dir))
            if sb is not None:
                sb.setValue(sb.maximum() if was_at_bottom else min(prev_val, sb.maximum()))
            return

        if sel_day:
            if not force:
                return
            txt = trace.read_daily_log(sel_day, tail_lines=400, base_dir=base_dir, category=cat)
            self.trace_view.setPlainText(txt)
            return
        seq = trace.seq()
        if not force and seq == self._last_trace_seq:
            return
        self._last_trace_seq = seq
        sb = self.trace_view.verticalScrollBar()
        was_at_bottom = (sb.value() >= sb.maximum() - 4) if sb is not None else True
        prev_val = sb.value() if sb is not None else 0
        self.trace_view.setPlainText(trace.format_text(category=cat))
        if sb is not None:
            sb.setValue(sb.maximum() if was_at_bottom else min(prev_val, sb.maximum()))

    def refresh_trace(self, force: bool = False) -> None:
        if force:
            self._sync_trace_controls()
        self._render_selected_trace(force=force)

    def copy_trace_log(self) -> int:
        from skynet.voice import get_voice_trace

        sel_day = self._selected_trace_day()
        cat = self.trace_filter_mode()
        base_dir = self._trace_base_dir()
        if cat == "seed_training":
            from skynet.nlu.skynet_seed_v2 import read_seed_training_daily_log, tail_seed_training_log

            if sel_day:
                raw_txt = read_seed_training_daily_log(sel_day, tail_lines=120, base_dir=base_dir)
                lines = raw_txt.splitlines() if raw_txt else []
            else:
                lines = tail_seed_training_log(120, base_dir=base_dir)
        elif sel_day:
            raw_txt = get_voice_trace().read_daily_log(
                sel_day, tail_lines=120, base_dir=base_dir, category=cat
            )
            lines = raw_txt.splitlines() if raw_txt else []
        else:
            lines = get_voice_trace().tail(120, category=cat)
        text = "\n".join(lines)
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self.trace_status_label.setText(
            f"Скопировано строк: {len(lines)}." if lines else "Журнал пуст — скопирована пустая строка."
        )
        return len(lines)

    def open_trace_log_file(self) -> bool:
        from skynet.voice import get_voice_trace

        trace = get_voice_trace()
        base_dir = self._trace_base_dir()
        sel_day = self._selected_trace_day()
        cat = self.trace_filter_mode()
        prefix = {
            "all": "voice_nlu_trace",
            "perf": "perf_trace",
            "actions": "actions_windows",
            "system": "system_health",
            "seed_training": "seed_training",
        }.get(cat, "voice_nlu_trace")
        path: Path | None = None
        if sel_day:
            if base_dir is not None:
                cand = base_dir / "logs" / f"{prefix}_{sel_day}.log"
                if cand.is_file():
                    path = cand
        else:
            lt = time.localtime()
            today_str = f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"
            if base_dir is not None:
                today_daily = base_dir / "logs" / f"{prefix}_{today_str}.log"
                if today_daily.is_file():
                    path = today_daily
            if path is None and cat == "all":
                fallback = trace.log_path
                if fallback is None and base_dir is not None:
                    fallback = base_dir / "voice_nlu_trace.log"
                if fallback is not None and fallback.is_file():
                    path = fallback
        if path is None or not path.is_file():
            self.trace_status_label.setText("Файл журнала ещё не создан.")
            return False
        try:
            os.startfile(str(path))
            self.trace_status_label.setText(f"Открыт файл: {path.name}")
            return True
        except OSError:
            self.trace_status_label.setText("Не удалось открыть файл журнала.")
            return False

    def clear_trace_log(self) -> None:
        from skynet.nlu.skynet_seed_v2 import clear_seed_training_log, get_seed_training_log_seq
        from skynet.voice import get_voice_trace

        cat = self.trace_filter_mode()
        if cat == "seed_training":
            clear_seed_training_log(base_dir=self._trace_base_dir())
            self._last_seed_trace_seq = get_seed_training_log_seq()
        else:
            trace = get_voice_trace()
            trace.clear()
            self._last_trace_seq = trace.seq()
        self.trace_view.clear()
        self.trace_status_label.setText("Журнал очищен.")

    def refresh(self) -> None:
        self.update_panel.refresh_context()
        self.refresh_trace(force=True)
        d = self.desktop
        if d.host.closed:
            self._hide_review_card()
            self.btn_clear_uncertain.hide()
            self.health_view.setPlainText("Сеанс закрыт — требуется перезапуск.")
            return
        try:
            health = d.host.health()
            self.health_note.setText(health.get("summary", ""))
            lines = [health.get("value", "")]
            pending_q = d.host.world.pending()
            uncertain_w = d.port.uncertain()
            if pending_q:
                lines.append("\nСпорная операция напоминания требует ручной сверки.")
            if uncertain_w:
                names = ", ".join(_diagnostic_skill_label(skill) for _, skill in uncertain_w)
                lines.append(
                    f"\nНепроверенных операций Windows: {len(uncertain_w)} ({names}).\n"
                    "Windows не подтвердила завершение этой операции автоматически (повтор не выполнялся). "
                    "На работу помощника это не влияет."
                )
            self.btn_clear_uncertain.setVisible(bool(uncertain_w))
            self.health_view.setPlainText("\n".join(lines))
        except Exception as exc:
            self.btn_clear_uncertain.hide()
            self.health_view.setPlainText(f"Не удалось прочитать диагностику ({type(exc).__name__}).")

    def _run_review(self) -> None:
        d = self.desktop
        if d.host.closed:
            self._hide_review_card()
            self.refresh()
            return
        if d.host.world.pending():
            if d.worker or d.standby or d.host.pending or d.host.dictating():
                self._hide_review_card()
                self.health_note.setText("Завершите ввод и остановите дежурство перед сверкой.")
                return
            try:
                proposal = d.host.review_queue()
            except Exception:
                d.host.cancel()
                self._hide_review_card()
                self.refresh()
                self.health_note.setText(
                    "Не удалось подготовить сверку напоминаний. Перезапустите помощника и проверьте журнал."
                )
                return
            self._review_mode = "queue"
            self._review_proposal = proposal
            self._review_uncertain_uid = None
            operation = "Добавление" if proposal.get("skill") == "CREATE_REMINDER" else "Отмена"
            if getattr(d.host, "policy", "strict_lab") == "ergonomic":
                self.review_title.setText(f"Сверка очереди напоминаний · {operation}")
            else:
                self.review_title.setText(f"Сверка напоминаний · {operation} · {proposal.get('operation', '')}")
            intro = (
                f"Версия очереди {proposal.get('revision')} совпадает с проверенным состоянием.\n"
                "Проверьте текущий список. Заявка останется в журнале без отметки об успехе. "
                "Программа не повторит её. Решение действительно одну минуту.\n\n"
            )
            lines = [
                time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(at)) + "  ·  " + body
                for at, body in sorted(proposal.get("entries") or ())
            ]
            self.review_body.setPlainText(intro + ("\n".join(lines) or "Напоминаний нет."))
            self.review_confirm_chk.setText("Список проверен. Разрешаю закрыть спор без повторного исполнения.")
            self.review_confirm_chk.setChecked(False)
            self.review_confirm_chk.show()
            self.btn_close_dispute.setText("Закрыть спор без повтора")
            self.btn_close_dispute.setEnabled(False)
            self.btn_cancel_dispute.setText("Оставить блокировку")
            self.review_card.show()
            return

        uncertain = d.port.uncertain()
        if uncertain:
            self._review_mode = "uncertain"
            self._review_proposal = None
            self._review_uncertain_uid = uncertain[0][0]
            self.review_title.setText("Неподтверждённые уведомления Windows")
            items_txt = "\n".join(f"• {_diagnostic_skill_label(skill)}" for _uid, skill in uncertain)
            self.review_body.setPlainText(
                f"{items_txt}\n\n"
                "Windows не подтвердила завершение этой операции автоматически (повтор не выполнялся). "
                "На работу помощника это не влияет."
            )
            self.review_confirm_chk.setChecked(False)
            self.review_confirm_chk.hide()
            self.btn_close_dispute.setText("Очистить уведомления")
            self.btn_close_dispute.setEnabled(True)
            self.btn_cancel_dispute.setText("Закрыть")
            self.review_card.show()
            return

        self._hide_review_card()
        self.health_note.setText("Спорных операций нет.")

    def clear_uncertain_notifications(self) -> int:
        d = self.desktop
        if d.host.closed:
            self._hide_review_card()
            self.refresh()
            return 0
        self._hide_review_card()
        rows = list(d.port.uncertain())
        if not rows:
            self.refresh()
            self.health_note.setText("Спорных операций нет.")
            return 0
        cleared = 0
        failed = False
        for uid, _skill in rows:
            try:
                d.host.admin("reviewed", uid)
                cleared += 1
            except Exception:
                failed = True
        self.refresh()
        self.health_note.setText(
            "Уведомления о неподтверждённых операциях Windows очищены."
            if not failed
            else "Не удалось очистить все уведомления Windows."
        )
        return cleared

    def _confirm_close_dispute(self) -> None:
        d = self.desktop
        if d.host.closed:
            self._hide_review_card()
            self.refresh()
            return
        mode = self._review_mode
        if mode == "uncertain":
            self.clear_uncertain_notifications()
            return
        if not self.review_confirm_chk.isChecked():
            return
        proposal = self._review_proposal
        self._hide_review_card()

        if mode == "queue" and proposal is not None:
            try:
                if d.host.close_queue_review(proposal.get("key")):
                    note = "Спор по напоминанию закрыт. Очередь не менялась. Заявка не повторялась."
                else:
                    note = "Срок истёк или состояние изменилось. Повторите сверку."
            except Exception:
                d.host.cancel()
                note = "Закрытие спора не подтверждено. Перезапустите помощника и проверьте журнал."
            self.refresh()
            self.health_note.setText(note)
            return

    def _cancel_dispute_review(self) -> None:
        mode = self._review_mode
        self._hide_review_card()
        if mode == "queue" and not self.desktop.host.closed:
            try:
                self.desktop.host.cancel()
            except Exception:
                pass
            self.health_note.setText("Сверка отменена. Блокировка сохранена.")
        elif mode == "uncertain":
            self.health_note.setText("Уведомления оставлены в списке.")
        else:
            self.health_note.setText("Сверка отменена.")


class TunnelsPage(QWidget):
    """Native SkynetVS Tunnel Manager (Microsoft Dev Tunnels) tab — zero modal dialogs, non-blocking worker."""

    _op_progress = Signal(int, str)
    _op_finished = Signal(int, object)

    def __init__(self, desktop, parent=None, *, manager_factory: Callable | None = None):
        super().__init__(parent)
        self.desktop = desktop
        self._manager_factory = manager_factory
        self._profiles: list = []
        self._last_result = None
        self._discovered_candidates: list[Path] = []
        self._worker_thread: threading.Thread | None = None
        self._cancel_event: threading.Event | None = None
        self._op_seq = 0
        self._busy = False
        self._auto_imported_once = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        body = QWidget(scroll)
        body.setMinimumWidth(0)
        body.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("Туннели", body)
        title.setObjectName("PageTitle")
        self.status_badge = QLabel("Не проверено", body)
        self.status_badge.setObjectName("TunnelStatusPill")
        self.status_badge.setProperty("tunnelTone", "idle")
        head.addWidget(title, 1)
        head.addWidget(self.status_badge)
        root.addLayout(head)

        # Card 1: Profiles & DevTunnel CLI / GitHub Auth
        c1, c1l = _card(body, spacing=8)
        c1_cap = QLabel("ПРОФИЛИ И АВТОРИЗАЦИЯ DEVTUNNEL", c1)
        c1_cap.setObjectName("SectionCap")
        c1_cap.setWordWrap(True)
        c1_cap.setMinimumWidth(0)
        c1_cap.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        c1l.addWidget(c1_cap)

        auth_row = QHBoxLayout()
        auth_row.setSpacing(8)
        self.cli_auth_label = QLabel("CLI и авторизация: нажмите «Проверить / Войти (GitHub)».", c1)
        self.cli_auth_label.setTextFormat(Qt.PlainText)
        self.cli_auth_label.setWordWrap(True)
        self.cli_auth_label.setMinimumWidth(0)
        self.cli_auth_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.cli_auth_label.setStyleSheet("color:#dcebe8;font-size:12px;")
        self.btn_auth_check = QPushButton("Проверить / Войти (GitHub)", c1)
        self.btn_auth_check.setObjectName("PrimaryBtn")
        auth_row.addWidget(self.cli_auth_label, 1)
        auth_row.addWidget(self.btn_auth_check)
        c1l.addLayout(auth_row)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(6)
        self.profile_combo = _WheelSafeComboBox(c1)
        self.profile_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.profile_combo.setMinimumContentsLength(12)
        self.profile_combo.setMaximumWidth(440)
        prof_row.addWidget(self.profile_combo, 1)
        prof_row.addStretch(1)
        c1l.addLayout(prof_row)

        prof_btns = _CompactFlowLayout(h_spacing=6, v_spacing=6)
        self.btn_import_toggle = QPushButton("Импортировать profiles.json", c1)
        self.btn_edit_profile_toggle = QPushButton("Добавить / изменить", c1)
        prof_btns.addWidget(self.btn_import_toggle)
        prof_btns.addWidget(self.btn_edit_profile_toggle)
        c1l.addLayout(prof_btns)

        # Collapsible inline import panel (0 QFileDialog!)
        self.import_panel = QFrame(c1)
        self.import_panel.setStyleSheet(
            "QFrame {background-color: rgba(12, 26, 38, 190); border: 1px solid rgba(136, 196, 188, 48); border-radius: 8px;}"
        )
        ipl = QVBoxLayout(self.import_panel)
        ipl.setContentsMargins(10, 8, 10, 8)
        ipl.setSpacing(6)

        self.discovered_import_bar = QFrame(self.import_panel)
        self.discovered_import_bar.setStyleSheet(
            "QFrame {background-color: rgba(38, 184, 160, 24); border: 1px solid rgba(76, 224, 200, 90); border-radius: 6px;}"
        )
        dibl = QHBoxLayout(self.discovered_import_bar)
        dibl.setContentsMargins(8, 5, 8, 5)
        dibl.setSpacing(6)
        self.discovered_import_label = QLabel("", self.discovered_import_bar)
        self.discovered_import_label.setTextFormat(Qt.PlainText)
        self.discovered_import_label.setWordWrap(True)
        self.discovered_import_label.setMinimumWidth(0)
        self.discovered_import_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.discovered_import_label.setStyleSheet(
            "color:#bfece4;font-size:11.5px;border:none;background:transparent;"
        )
        self.btn_import_discovered = QPushButton("Импортировать в 1 клик", self.discovered_import_bar)
        self.btn_import_discovered.setObjectName("PrimaryBtn")
        dibl.addWidget(self.discovered_import_label, 1)
        dibl.addWidget(self.btn_import_discovered)
        self.discovered_import_bar.hide()
        ipl.addWidget(self.discovered_import_bar)

        imp_custom_row = QHBoxLayout()
        imp_custom_row.setSpacing(6)
        self.import_path_input = QLineEdit(self.import_panel)
        self.import_path_input.setMinimumWidth(0)
        self.import_path_input.setPlaceholderText("Путь к готовому файлу profiles.json (исходный файл не меняется)")
        self.btn_import_custom = QPushButton("Импортировать", self.import_panel)
        imp_custom_row.addWidget(self.import_path_input, 1)
        imp_custom_row.addWidget(self.btn_import_custom)
        ipl.addLayout(imp_custom_row)
        self.import_panel.hide()
        c1l.addWidget(self.import_panel)

        # Collapsible Add/Edit profile form
        self.profile_form_panel = QFrame(c1)
        self.profile_form_panel.setStyleSheet(
            "QFrame {background-color: rgba(12, 26, 38, 190); border: 1px solid rgba(136, 196, 188, 48); border-radius: 8px;}"
        )
        pfl = QFormLayout(self.profile_form_panel)
        pfl.setContentsMargins(10, 8, 10, 8)
        pfl.setSpacing(6)
        self.input_prof_name = QLineEdit(self.profile_form_panel)
        self.input_prof_name.setPlaceholderText("Напр.: work")
        self.input_prof_tid = QLineEdit(self.profile_form_panel)
        self.input_prof_tid.setPlaceholderText("Напр.: my-project.euw")
        self.input_prof_ports = QLineEdit(self.profile_form_panel)
        self.input_prof_ports.setPlaceholderText("Напр.: 3000, 8080")
        self.input_prof_public = QLineEdit(self.profile_form_panel)
        self.input_prof_public.setPlaceholderText("Необязательно, подмножество портов (напр.: 3000)")
        pfl.addRow("Имя", self.input_prof_name)
        pfl.addRow("Tunnel ID", self.input_prof_tid)
        pfl.addRow("Порты", self.input_prof_ports)
        pfl.addRow("Public порты", self.input_prof_public)

        pf_btns = QHBoxLayout()
        pf_btns.setSpacing(6)
        self.btn_save_profile = QPushButton("Сохранить профиль", self.profile_form_panel)
        self.btn_save_profile.setObjectName("PrimaryBtn")
        self.btn_delete_profile = QPushButton("Удалить", self.profile_form_panel)
        self.btn_delete_profile.setObjectName("DangerBtn")
        self.btn_cancel_profile = QPushButton("Свернуть", self.profile_form_panel)
        pf_btns.addWidget(self.btn_save_profile)
        pf_btns.addWidget(self.btn_delete_profile)
        pf_btns.addWidget(self.btn_cancel_profile)
        pf_btns.addStretch(1)
        pfl.addRow(pf_btns)
        self.profile_form_panel.hide()
        c1l.addWidget(self.profile_form_panel)

        root.addWidget(c1)

        # Card 2: Actions (all 6 non-blocking actions + inline Public ACL confirmation + log viewer)
        c2, c2l = _card(body, spacing=8)
        c2_cap = QLabel("УПРАВЛЕНИЕ ТУННЕЛЕМ", c2)
        c2_cap.setObjectName("SectionCap")
        c2_cap.setWordWrap(True)
        c2_cap.setMinimumWidth(0)
        c2_cap.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        c2l.addWidget(c2_cap)

        act_row1 = _CompactFlowLayout(h_spacing=6, v_spacing=6)
        self.btn_refresh_status = QPushButton("Обновить статус", c2)
        self.btn_start_tunnel = QPushButton("Включить туннель", c2)
        self.btn_start_tunnel.setObjectName("PrimaryBtn")
        self.btn_stop_tunnel = QPushButton("Выключить туннель", c2)
        self.btn_stop_tunnel.setObjectName("DangerBtn")
        act_row1.addWidget(self.btn_refresh_status)
        act_row1.addWidget(self.btn_start_tunnel)
        act_row1.addWidget(self.btn_stop_tunnel)
        c2l.addLayout(act_row1)

        act_row2 = _CompactFlowLayout(h_spacing=6, v_spacing=6)
        self.btn_copy_all_urls = QPushButton("Копировать все URL", c2)
        self.btn_public_acl = QPushButton("Открыть Public доступ…", c2)
        self.btn_toggle_logs = QPushButton("Журнал (20 строк)", c2)
        act_row2.addWidget(self.btn_copy_all_urls)
        act_row2.addWidget(self.btn_public_acl)
        act_row2.addWidget(self.btn_toggle_logs)
        c2l.addLayout(act_row2)

        # Inline Public ACL confirmation warning bar (0 QMessageBox!)
        self.public_confirm_bar = QFrame(c2)
        self.public_confirm_bar.setObjectName("DecisionCard")
        pcl = QVBoxLayout(self.public_confirm_bar)
        pcl.setContentsMargins(10, 8, 10, 8)
        pcl.setSpacing(6)
        self.public_confirm_label = QLabel(
            "Открытие Public-доступа (+Anonymous [Connect]) сделает указанные порты доступными по HTTPS "
            "без авторизации Microsoft/GitHub. Выполняйте только если это нужно для работы.",
            self.public_confirm_bar,
        )
        self.public_confirm_label.setTextFormat(Qt.PlainText)
        self.public_confirm_label.setWordWrap(True)
        self.public_confirm_label.setMinimumWidth(0)
        self.public_confirm_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.public_confirm_label.setStyleSheet("color:#ffe3a8;font-size:12px;")
        pcl.addWidget(self.public_confirm_label)
        pc_btns = QHBoxLayout()
        pc_btns.setSpacing(6)
        self.btn_confirm_public = QPushButton("Подтверждаю открытие Public портов", self.public_confirm_bar)
        self.btn_confirm_public.setObjectName("ApproveBtn")
        self.btn_cancel_public = QPushButton("Отмена", self.public_confirm_bar)
        pc_btns.addWidget(self.btn_confirm_public)
        pc_btns.addWidget(self.btn_cancel_public)
        pc_btns.addStretch(1)
        pcl.addLayout(pc_btns)
        self.public_confirm_bar.hide()
        c2l.addWidget(self.public_confirm_bar)

        fb_row = QHBoxLayout()
        fb_row.setSpacing(6)
        self.feedback_label = QLabel("", c2)
        self.feedback_label.setTextFormat(Qt.PlainText)
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setMinimumWidth(0)
        self.feedback_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.feedback_label.setStyleSheet("color:#8df5e5;font-size:12px;")
        self.btn_cancel_op = QPushButton("Отменить", c2)
        self.btn_cancel_op.setObjectName("DangerBtn")
        self.btn_cancel_op.hide()
        fb_row.addWidget(self.feedback_label, 1)
        fb_row.addWidget(self.btn_cancel_op)
        c2l.addLayout(fb_row)

        self.logs_view = QPlainTextEdit(c2)
        self.logs_view.setReadOnly(True)
        self.logs_view.setMaximumHeight(160)
        self.logs_view.setStyleSheet(
            "QPlainTextEdit {font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px;}"
        )
        self.logs_view.hide()
        c2l.addWidget(self.logs_view)
        root.addWidget(c2)

        # Card 3: Ports & HTTPS URLs
        c3, c3l = _card(body, spacing=8)
        c3_cap = QLabel("ПОРТЫ И HTTPS-АДРЕСА", c3)
        c3_cap.setObjectName("SectionCap")
        c3_cap.setWordWrap(True)
        c3_cap.setMinimumWidth(0)
        c3_cap.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        c3l.addWidget(c3_cap)

        self.ports_container = QWidget(c3)
        self.ports_container.setMinimumWidth(0)
        self.ports_layout = QVBoxLayout(self.ports_container)
        self.ports_layout.setContentsMargins(0, 0, 0, 0)
        self.ports_layout.setSpacing(6)
        c3l.addWidget(self.ports_container)
        root.addWidget(c3)

        root.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # Wire signals
        self._op_progress.connect(self._on_op_progress)
        self._op_finished.connect(self._on_op_finished)
        self.btn_auth_check.clicked.connect(self.check_or_login_github)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_selection_changed)
        self.btn_import_toggle.clicked.connect(self._toggle_import_panel)
        self.btn_edit_profile_toggle.clicked.connect(self._toggle_profile_form)
        self.btn_import_discovered.clicked.connect(self._import_discovered_file)
        self.btn_import_custom.clicked.connect(self._import_custom_file)
        self.btn_save_profile.clicked.connect(self.save_profile_form)
        self.btn_delete_profile.clicked.connect(self.delete_selected_profile)
        self.btn_cancel_profile.clicked.connect(self.profile_form_panel.hide)
        self.btn_refresh_status.clicked.connect(self.refresh_tunnel_status)
        self.btn_start_tunnel.clicked.connect(self.start_selected_tunnel)
        self.btn_stop_tunnel.clicked.connect(self.stop_selected_tunnel)
        self.btn_copy_all_urls.clicked.connect(self.copy_all_urls)
        self.btn_public_acl.clicked.connect(self._show_public_confirm)
        self.btn_confirm_public.clicked.connect(self._confirm_grant_public)
        self.btn_cancel_public.clicked.connect(self.public_confirm_bar.hide)
        self.btn_toggle_logs.clicked.connect(self.toggle_logs_view)
        self.btn_cancel_op.clicked.connect(self.cancel_active_operation)

        self.refresh(auto_import=False)
        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

    def _profile_path(self) -> Path | None:
        if self.desktop.host.closed:
            return None
        return Path(self.desktop.host.profile.path)

    def make_manager(self, profile_path: Path | None = None):
        from skynet.nlu.devtunnel_v2 import DevTunnelManager

        pp = profile_path or self._profile_path()
        if pp is None:
            return None
        if callable(self._manager_factory):
            return self._manager_factory(pp)
        return DevTunnelManager(pp)

    def selected_profile_name(self) -> str:
        return str(self.profile_combo.currentData() or "").strip()

    def _selected_profile(self):
        name = self.selected_profile_name()
        for prof in self._profiles:
            if prof.name == name:
                return prof
        return None

    def is_busy(self) -> bool:
        return bool(self._busy)

    def _set_busy(self, busy: bool, label: str = "") -> None:
        self._busy = bool(busy)
        for btn in (
            self.btn_auth_check,
            self.btn_refresh_status,
            self.btn_start_tunnel,
            self.btn_stop_tunnel,
            self.btn_public_acl,
            self.btn_confirm_public,
        ):
            btn.setEnabled(not self._busy)
        self.btn_cancel_op.setVisible(self._busy)
        if label:
            self.feedback_label.setText(label)

    def _sync_buttons_state(self) -> None:
        has_prof = self._selected_profile() is not None
        if not self._busy:
            self.btn_refresh_status.setEnabled(has_prof)
            self.btn_start_tunnel.setEnabled(has_prof)
            self.btn_stop_tunnel.setEnabled(has_prof)
            self.btn_public_acl.setEnabled(has_prof and bool(self._selected_profile().public_ports))
            self.btn_toggle_logs.setEnabled(has_prof)
        urls = getattr(self._last_result, "urls", None) or {}
        self.btn_copy_all_urls.setEnabled(bool(urls))

    def _refresh_discovered_candidates(self) -> None:
        from skynet.nlu.devtunnel_v2 import discover_legacy_tunnel_profiles_candidates

        self._discovered_candidates = discover_legacy_tunnel_profiles_candidates()
        if self._discovered_candidates:
            first = self._discovered_candidates[0]
            self.discovered_import_label.setText(f"Найден готовый файл: {first}")
            self.discovered_import_bar.show()
        else:
            self.discovered_import_bar.hide()

    def refresh(self, *, auto_import: bool = False) -> None:
        from skynet.nlu.devtunnel_v2 import (
            auto_import_legacy_profiles_if_empty,
            load_profiles,
        )

        pp = self._profile_path()
        if pp is None:
            return
        imported_src = None
        if auto_import and not self._auto_imported_once:
            self._auto_imported_once = True
            self._profiles, imported_src = auto_import_legacy_profiles_if_empty(pp)
        else:
            self._profiles = load_profiles(pp)

        prev_name = self.selected_profile_name()
        self.profile_combo.blockSignals(True)
        try:
            self.profile_combo.clear()
            if not self._profiles:
                self.profile_combo.addItem("Нет сохранённых профилей", "")
            else:
                for prof in self._profiles:
                    ports_txt = ", ".join(map(str, prof.expected_ports))
                    self.profile_combo.addItem(f"{prof.name} · {prof.tunnel_id} ({ports_txt})", prof.name)
                idx = self.profile_combo.findData(prev_name)
                if idx >= 0:
                    self.profile_combo.setCurrentIndex(idx)
        finally:
            self.profile_combo.blockSignals(False)

        self._refresh_discovered_candidates()
        mgr = self.make_manager(pp)
        exe = mgr.resolve_exe() if mgr is not None else None
        if exe is not None and not getattr(self._last_result, "login_account", ""):
            self.cli_auth_label.setText(f"CLI найден ({exe.name}). Нажмите «Проверить / Войти (GitHub)».")
        elif exe is None:
            self.cli_auth_label.setText("CLI devtunnel.exe не найден (установите Microsoft.devtunnel через winget).")
        if imported_src is not None:
            self.feedback_label.setText(f"Автоматически импортированы профили из {imported_src.name}.")
        self._rebuild_ports_list()
        self._sync_buttons_state()

    def _on_profile_selection_changed(self) -> None:
        self.public_confirm_bar.hide()
        prof = self._selected_profile()
        if prof is not None and self.profile_form_panel.isVisible():
            self._fill_profile_form(prof)
        if self._last_result is not None and getattr(self._last_result, "profile_name", "") != self.selected_profile_name():
            self._last_result = None
            self.status_badge.setText("Не проверено")
            self.status_badge.setProperty("tunnelTone", "idle")
            self.status_badge.style().unpolish(self.status_badge)
            self.status_badge.style().polish(self.status_badge)
        self._rebuild_ports_list()
        self._sync_buttons_state()

    def _toggle_import_panel(self) -> None:
        want = not self.import_panel.isVisible()
        if want:
            self._refresh_discovered_candidates()
        self.import_panel.setVisible(want)

    def _fill_profile_form(self, prof) -> None:
        if prof is None:
            self.input_prof_name.clear()
            self.input_prof_tid.clear()
            self.input_prof_ports.clear()
            self.input_prof_public.clear()
            self.btn_delete_profile.setEnabled(False)
            return
        self.input_prof_name.setText(prof.name)
        self.input_prof_tid.setText(prof.tunnel_id)
        self.input_prof_ports.setText(", ".join(map(str, prof.expected_ports)))
        self.input_prof_public.setText(", ".join(map(str, prof.public_ports)))
        self.btn_delete_profile.setEnabled(True)

    def _toggle_profile_form(self) -> None:
        want = not self.profile_form_panel.isVisible()
        if want:
            self._fill_profile_form(self._selected_profile())
        self.profile_form_panel.setVisible(want)

    def _import_discovered_file(self) -> None:
        if not self._discovered_candidates:
            self.feedback_label.setText("Готовый profiles.json на Рабочем столе не найден.")
            return
        self._do_import_file(self._discovered_candidates[0])

    def _import_custom_file(self) -> None:
        raw = self.import_path_input.text().strip().strip('"')
        if not raw:
            self.feedback_label.setText("Укажите путь к файлу profiles.json.")
            return
        self._do_import_file(Path(raw))

    def _do_import_file(self, src: Path) -> None:
        from skynet.nlu.devtunnel_v2 import import_profiles_json

        pp = self._profile_path()
        if pp is None:
            return
        try:
            imported = import_profiles_json(pp, src, merge=True)
        except (ValueError, OSError) as exc:
            self.feedback_label.setText(str(exc))
            return
        self.import_panel.hide()
        self.import_path_input.clear()
        self.refresh(auto_import=False)
        self.feedback_label.setText(f"Импортировано профилей: {len(imported)} (из {src.name}).")

    def save_profile_form(self) -> None:
        from skynet.nlu.devtunnel_v2 import parse_ports_csv, upsert_profile, validate_tunnel_profile

        pp = self._profile_path()
        if pp is None:
            return
        try:
            exp_ports = parse_ports_csv(self.input_prof_ports.text(), allow_empty=False, label="Порты")
            pub_ports = parse_ports_csv(self.input_prof_public.text(), allow_empty=True, label="Public порты")
            prof = validate_tunnel_profile(
                self.input_prof_name.text(),
                self.input_prof_tid.text(),
                list(exp_ports),
                list(pub_ports),
            )
            upsert_profile(pp, prof)
        except (ValueError, OSError) as exc:
            self.feedback_label.setText(str(exc))
            return
        self.profile_form_panel.hide()
        self.refresh(auto_import=False)
        idx = self.profile_combo.findData(prof.name)
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)
        self.feedback_label.setText(f"Профиль «{prof.name}» сохранён.")

    def delete_selected_profile(self) -> None:
        from skynet.nlu.devtunnel_v2 import delete_profile

        pp = self._profile_path()
        name = self.selected_profile_name()
        if pp is None or not name:
            return
        try:
            delete_profile(pp, name)
        except (ValueError, OSError) as exc:
            self.feedback_label.setText(str(exc))
            return
        self._last_result = None
        self.profile_form_panel.hide()
        self.refresh(auto_import=False)
        self.feedback_label.setText(f"Профиль «{name}» удалён.")

    def _run_async(self, label: str, fn: Callable) -> None:
        shell = getattr(self.desktop, "modern_shell", None)
        if self._busy or bool(getattr(shell, "_devtunnel_active", False)):
            self.feedback_label.setText("Дождитесь завершения текущей операции DevTunnel.")
            return
        self._op_seq += 1
        seq = self._op_seq
        cancel_ev = threading.Event()
        self._cancel_event = cancel_ev
        self._set_busy(True, label)

        def _worker():
            try:
                res = fn(lambda msg: self._op_progress.emit(seq, str(msg)), cancel_ev)
            except Exception as exc:
                from skynet.nlu.devtunnel_v2 import DevTunnelResult

                res = DevTunnelResult(
                    ok=False,
                    action="error",
                    error_code="unexpected_error",
                    message=f"Ошибка DevTunnel: {exc}",
                )
            self._op_finished.emit(seq, res)

        t = threading.Thread(target=_worker, name="skynet-devtunnel-ui", daemon=True)
        self._worker_thread = t
        t.start()

    def cancel_active_operation(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.feedback_label.setText("Отменяю операцию DevTunnel…")

    def _on_op_progress(self, seq: int, message: str) -> None:
        if seq != self._op_seq:
            return
        self.feedback_label.setText(message)

    def _on_op_finished(self, seq: int, result) -> None:
        if seq != self._op_seq:
            return
        self._set_busy(False)
        self.apply_external_result(result)

    def apply_external_result(self, result) -> None:
        if result is None:
            return
        self._last_result = result
        if getattr(result, "login_account", ""):
            self.cli_auth_label.setText(f"GitHub / DevTunnel: {result.login_account}")
        elif getattr(result, "error_code", "") == "cli_missing":
            self.cli_auth_label.setText("CLI devtunnel.exe не найден.")
        elif getattr(result, "error_code", "") == "not_logged_in":
            self.cli_auth_label.setText("Не авторизован. Нажмите «Проверить / Войти (GitHub)».")

        if getattr(result, "action", "") != "login":
            if getattr(result, "running", False):
                if getattr(result, "external_host", False):
                    self.status_badge.setText("Активен (внешний)")
                else:
                    pid = getattr(result, "owned_pid", None)
                    self.status_badge.setText(f"Активен · PID {pid}" if pid else "Активен")
                tone = "active"
            elif getattr(result, "ok", False):
                self.status_badge.setText("Отключён")
                tone = "idle"
            else:
                self.status_badge.setText("Требует внимания")
                tone = "warn"
            self.status_badge.setProperty("tunnelTone", tone)
            self.status_badge.style().unpolish(self.status_badge)
            self.status_badge.style().polish(self.status_badge)

        if getattr(result, "message", ""):
            self.feedback_label.setText(result.message)
        if getattr(result, "needs_public_confirmation", False):
            missing = ", ".join(map(str, getattr(result, "missing_public_ports", ())))
            self.public_confirm_label.setText(
                f"Порты {missing} не имеют Public-доступа (+Anonymous [Connect]). "
                "Подтвердите открытие Public-доступа вручную:"
            )
            self.public_confirm_bar.show()
        elif getattr(result, "action", "") == "grant_public" and getattr(result, "ok", False):
            self.public_confirm_bar.hide()

        self._rebuild_ports_list()
        self._sync_buttons_state()
        if self.logs_view.isVisible():
            self._refresh_logs_content()

    def check_or_login_github(self) -> None:
        mgr = self.make_manager()
        if mgr is None:
            return
        self._run_async(
            "Проверяю авторизацию DevTunnel…",
            lambda on_prog, cev: mgr.ensure_logged_in(
                auto_login_github=True, on_progress=on_prog, cancel_event=cev
            ),
        )

    def refresh_tunnel_status(self) -> None:
        mgr = self.make_manager()
        name = self.selected_profile_name()
        if mgr is None or not name:
            self.feedback_label.setText("Сначала выберите или добавьте профиль туннеля.")
            return
        self._run_async(
            f"Проверяю статус туннеля {name}…",
            lambda _on_prog, _cev: mgr.status_profile(name),
        )

    def start_selected_tunnel(self) -> None:
        mgr = self.make_manager()
        name = self.selected_profile_name()
        if mgr is None or not name:
            self.feedback_label.setText("Сначала выберите или добавьте профиль туннеля.")
            return
        self._run_async(
            f"Включаю туннель {name}…",
            lambda on_prog, cev: mgr.start_profile(
                name, auto_login_github=True, on_progress=on_prog, cancel_event=cev
            ),
        )

    def stop_selected_tunnel(self) -> None:
        mgr = self.make_manager()
        name = self.selected_profile_name()
        if mgr is None or not name:
            self.feedback_label.setText("Сначала выберите профиль туннеля.")
            return
        self._run_async(
            f"Выключаю туннель {name}…",
            lambda on_prog, cev: mgr.stop_profile(name, on_progress=on_prog, cancel_event=cev),
        )

    def _show_public_confirm(self) -> None:
        prof = self._selected_profile()
        if prof is None or not prof.public_ports:
            self.feedback_label.setText("В выбранном профиле не заданы Public-порты.")
            return
        ports_txt = ", ".join(map(str, prof.public_ports))
        self.public_confirm_label.setText(
            f"Открыть Public-доступ (+Anonymous [Connect]) для портов {ports_txt} профиля «{prof.name}»? "
            "Порты станут доступны по HTTPS без авторизации Microsoft/GitHub."
        )
        self.public_confirm_bar.show()

    def _confirm_grant_public(self) -> None:
        mgr = self.make_manager()
        name = self.selected_profile_name()
        if mgr is None or not name:
            return
        self.public_confirm_bar.hide()
        self._run_async(
            f"Применяю Public ACL для {name}…",
            lambda _on_prog, _cev: mgr.grant_public_ports(name, ui_confirmed=True),
        )

    def _copy_text(self, text: str, note: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
            self.feedback_label.setText(note)

    def copy_all_urls(self) -> None:
        urls = getattr(self._last_result, "urls", None) or {}
        if not urls:
            self.feedback_label.setText("Нет активных HTTPS-адресов для копирования. Нажмите «Обновить статус».")
            return
        lines = [f"{port}: {url}" for port, url in sorted(urls.items())]
        self._copy_text("\n".join(lines), f"Скопировано адресов: {len(lines)}.")

    def _refresh_logs_content(self) -> None:
        mgr = self.make_manager()
        name = self.selected_profile_name()
        if mgr is None or not name:
            self.logs_view.setPlainText("Выберите профиль для просмотра журнала.")
            return
        self.logs_view.setPlainText(mgr.read_latest_logs(name, tail_lines=20))

    def toggle_logs_view(self) -> None:
        want = not self.logs_view.isVisible()
        self.logs_view.setVisible(want)
        if want:
            self._refresh_logs_content()

    def _rebuild_ports_list(self) -> None:
        while self.ports_layout.count():
            item = self.ports_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        prof = self._selected_profile()
        if prof is None:
            empty = QLabel("Добавьте профиль или импортируйте profiles.json, чтобы увидеть порты и адреса.", self.ports_container)
            empty.setObjectName("MutedNote")
            empty.setWordWrap(True)
            empty.setMinimumWidth(0)
            empty.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.ports_layout.addWidget(empty)
            return

        res = self._last_result
        urls = dict(getattr(res, "urls", None) or {}) if res and getattr(res, "profile_name", "") == prof.name else {}
        actual_pub = set(getattr(res, "public_ports", ()) or ()) if res and getattr(res, "profile_name", "") == prof.name else set()
        missing_pub = set(getattr(res, "missing_public_ports", ()) or ()) if res and getattr(res, "profile_name", "") == prof.name else set()
        declared_pub = set(prof.public_ports)
        all_ports = sorted(set(prof.expected_ports) | set(urls.keys()))

        for port in all_ports:
            row_card = QFrame(self.ports_container)
            row_card.setStyleSheet(
                "QFrame {background-color: #0b141f; border: 1px solid rgba(136, 196, 188, 40); border-radius: 8px;}"
            )
            rl = QHBoxLayout(row_card)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(8)

            port_lbl = QLabel(f"Порт {port}", row_card)
            port_lbl.setStyleSheet("font-weight:600;color:#eff8f6;border:none;background:transparent;")
            rl.addWidget(port_lbl)

            if port in actual_pub:
                badge_txt = "Public"
                badge_css = "background:rgba(38,184,160,36);border:1px solid #4ae0ca;border-radius:7px;padding:2px 7px;color:#9af8e8;font-size:11px;font-weight:600;"
            elif port in missing_pub or port in declared_pub:
                badge_txt = "Public (ожидает ACL)" if port in missing_pub else "Public"
                badge_css = "background:rgba(240,179,71,34);border:1px solid rgba(245,179,66,140);border-radius:7px;padding:2px 7px;color:#ffe0a3;font-size:11px;font-weight:600;"
            else:
                badge_txt = "Private"
                badge_css = "background:rgba(130,160,156,22);border:1px solid rgba(130,160,156,68);border-radius:7px;padding:2px 7px;color:#a8c4c0;font-size:11px;"
            badge = QLabel(badge_txt, row_card)
            badge.setStyleSheet(badge_css)
            rl.addWidget(badge)

            url_str = urls.get(port, "")
            url_lbl = QLabel(url_str or "Нажмите «Обновить статус» или «Включить туннель»", row_card)
            url_lbl.setTextFormat(Qt.PlainText)
            url_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            url_lbl.setWordWrap(True)
            url_lbl.setMinimumWidth(0)
            url_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            url_lbl.setStyleSheet(
                "color:#8df5e5;font-size:11.5px;border:none;background:transparent;"
                if url_str
                else "color:#7d9895;font-size:11.5px;border:none;background:transparent;"
            )
            rl.addWidget(url_lbl, 1)

            btn_copy = QPushButton("Копировать", row_card)
            btn_copy.setEnabled(bool(url_str))
            btn_copy.clicked.connect(
                lambda _c=False, p=port, u=url_str: self._copy_text(u, f"Скопирован адрес порта {p}.")
            )
            rl.addWidget(btn_copy)
            self.ports_layout.addWidget(row_card)

    def shutdown(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        t = self._worker_thread
        if t is not None and t.is_alive():
            try:
                t.join(timeout=1.5)
            except Exception:
                pass
        self._worker_thread = None
