"""Compact SkynetVS Companion widget (74x74 sphere <-> 324px card).

Key invariants:
- Hosts the SINGLE shared Orb instance when in compact surface mode.
- Uses Qt.WA_ShowWithoutActivating so automatic expansion NEVER steals focus
  from a background editor or active application.
- Places final geometry strictly inside available workarea BEFORE reveal.
- Guards Approve if a very long target cannot be displayed cleanly in compact mode,
  offering 'Полный вид' while keeping 'Отменить' always visible & keyboard-accessible.
"""
from __future__ import annotations

from math import cos, pi, radians, sin, sqrt

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import (
    QActionGroup,
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.indication import Core, Mic
from .state import (
    CORE_LABELS,
    MIC_LABELS,
    UIState,
    format_compact_placeholder,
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
from .card_events import bind_card
from .icons import make_icon

_QUICK_ACTION_ICONS: dict[str, str] = {
    "ack_due": "check",
    "edit_reminder_time": "edit",
    "cancel_reminder": "close",
    "restore_reminder": "undo",
    "undo_audio": "undo",
}

ORB_COLLAPSED_SIDE = 74
CARD_WIDTH = 324
EDGE_PAD = 10


def _segment_intersects_rect(p1: QPointF, p2: QPointF, rect: QRectF) -> bool:
    """Exact Liang-Barsky 2D segment-vs-AABB intersection test for compact neural Readability Mask."""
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


# Compact 324 px Mainframe neural backdrop topology:
# 6 circular Tier-0 roots around the Orb (3 left + 3 right) -> wing nodes -> 2 rotating 7-vertex
# geodesic mini-hubs (hub_r=6.2 px) + soft descending side-margin branches.
# Format: (side, param_a, param_b, is_hub, hub_r, tier)
#   * tier == 0: param_a = angle_deg, param_b = 0.0 (radial root at r_anchor around (cx, cy))
#   * tier == 1: param_a = u_out (0..1 outward in wing), param_b = y_offset in units of r_anchor
#   * tier == 2: param_a = u_out (0..1 outward in wing), param_b = y_mode
#                (is_hub -> y offset px from cy; else relative vertical progression down card margin)
_COMPACT_NEURAL_NODES: tuple[tuple[int, float, float, bool, float, int], ...] = (
    # Left hemisphere (0..9)
    (-1, 218.0, 0.0, False, 0.0, 0),    # 0: upper-left circular root
    (-1, 180.0, 0.0, False, 0.0, 0),    # 1: mid-left circular root
    (-1, 142.0, 0.0, False, 0.0, 0),    # 2: lower-left circular root
    (-1, 0.34, -0.72, False, 0.0, 1),   # 3: upper-left wing relay
    (-1, 0.36, 0.04, False, 0.0, 1),    # 4: mid-left wing relay
    (-1, 0.32, 0.74, False, 0.0, 1),    # 5: lower-left wing relay
    (-1, 0.74, -4.0, True, 6.2, 2),     # 6: Left 7-vertex geodesic mini-hub (r=6.2 px)
    (-1, 0.89, 0.38, False, 0.0, 2),    # 7: left-margin upper descending node
    (-1, 0.93, 0.68, False, 0.0, 2),    # 8: left-margin lower descending node
    (-1, 0.91, 0.92, False, 0.0, 2),    # 9: left-margin bottom terminal
    # Right hemisphere (10..19)
    (1, -38.0, 0.0, False, 0.0, 0),     # 10: upper-right circular root
    (1, 0.0, 0.0, False, 0.0, 0),       # 11: mid-right circular root
    (1, 38.0, 0.0, False, 0.0, 0),      # 12: lower-right circular root
    (1, 0.36, -0.66, False, 0.0, 1),    # 13: upper-right wing relay
    (1, 0.34, 0.10, False, 0.0, 1),     # 14: mid-right wing relay
    (1, 0.35, 0.78, False, 0.0, 1),     # 15: lower-right wing relay
    (1, 0.74, 5.0, True, 6.2, 2),       # 16: Right 7-vertex geodesic mini-hub (r=6.2 px)
    (1, 0.89, 0.42, False, 0.0, 2),     # 17: right-margin upper descending node
    (1, 0.93, 0.71, False, 0.0, 2),     # 18: right-margin lower descending node
    (1, 0.91, 0.93, False, 0.0, 2),     # 19: right-margin bottom terminal
)

_COMPACT_NEURAL_EDGES: tuple[tuple[int, int, float, bool], ...] = (
    # Left wing + descending margin
    (0, 3, 0.06, True),
    (0, 4, 0.22, True),
    (1, 4, 0.38, True),
    (1, 5, 0.54, True),
    (2, 5, 0.70, True),
    (3, 6, 0.14, True),
    (4, 6, 0.46, True),
    (5, 6, 0.78, False),
    (3, 4, 0.31, False),
    (4, 5, 0.63, False),
    (6, 7, 0.25, True),
    (5, 7, 0.58, False),
    (7, 8, 0.42, True),
    (8, 9, 0.76, False),
    # Right wing + descending margin
    (10, 13, 0.11, True),
    (10, 14, 0.27, True),
    (11, 14, 0.43, True),
    (11, 15, 0.59, True),
    (12, 15, 0.75, True),
    (13, 16, 0.19, True),
    (14, 16, 0.51, True),
    (15, 16, 0.83, False),
    (13, 14, 0.36, False),
    (14, 15, 0.68, False),
    (16, 17, 0.30, True),
    (15, 17, 0.64, False),
    (17, 18, 0.48, True),
    (18, 19, 0.82, False),
)


class MicLevelMeter(QWidget):
    """Lightweight QPainter microphone level meter strictly gated by R40 active Mic states."""

    def __init__(self, parent=None, *, detailed: bool = False):
        super().__init__(parent)
        self._detailed = bool(detailed)
        self.level: float = 0.0
        self.db_fs: float = -60.0
        self.active: bool = False
        if self._detailed:
            self.setMinimumHeight(24)
            self.setMaximumHeight(26)
            self.setMinimumWidth(220)
        else:
            self.setFixedSize(56, 18)
        self._sync_tooltip()

    def _sync_tooltip(self) -> None:
        if self.active:
            self.setToolTip(f"Уровень сигнала микрофона: {self.db_fs:.1f} дБ ({int(round(self.level * 100))}%)")
        else:
            self.setToolTip("Уровень сигнала микрофона: вход закрыт (-60.0 дБ)")

    def set_reading(self, level: float, db_fs: float, *, active: bool) -> None:
        act = bool(active)
        lvl = min(1.0, max(0.0, float(level))) if act else 0.0
        db = min(0.0, max(-60.0, float(db_fs))) if (act and lvl > 0.0) else -60.0
        if (
            act == self.active
            and abs(lvl - self.level) < 0.002
            and abs(db - self.db_fs) < 0.08
        ):
            return
        self.active = act
        self.level = lvl
        self.db_fs = db
        self._sync_tooltip()
        self.update()

    def paintEvent(self, event) -> None:
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = float(self.width()), float(self.height())
            if not self._detailed:
                p.setBrush(QColor(8, 15, 23))
                border = QColor(74, 224, 202, 130) if self.active else QColor(132, 188, 180, 58)
                p.setPen(QPen(border, 1.0))
                p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 6.0, 6.0)
                bars = 10
                pad_x = 5.0
                gap = 2.0
                avail = max(10.0, w - pad_x * 2 - gap * (bars - 1))
                bw = avail / bars
                p.setPen(Qt.NoPen)
                for i in range(bars):
                    thresh = (i + 0.45) / bars
                    lit = self.active and self.level >= thresh
                    if lit:
                        color = QColor("#f26d6d") if i >= 9 else QColor("#f5c258") if i >= 7 else QColor("#3fe4c8")
                    else:
                        color = QColor(74, 224, 202, 36) if self.active else QColor(136, 176, 172, 26)
                    bh = 6.0 + (i / (bars - 1)) * (h - 10.0)
                    bx = pad_x + i * (bw + gap)
                    by = (h - bh) * 0.5
                    p.setBrush(color)
                    p.drawRoundedRect(QRectF(bx, by, bw, bh), 1.2, 1.2)
                return

            text_w = 152.0
            bar_w = max(80.0, w - text_w - 8.0)
            p.setBrush(QColor(8, 15, 23))
            border = QColor(74, 224, 202, 135) if self.active else QColor(132, 188, 180, 58)
            p.setPen(QPen(border, 1.0))
            p.drawRoundedRect(QRectF(0.5, 1.5, bar_w - 1.0, h - 3.0), 6.0, 6.0)

            bars = 24
            pad_x = 6.0
            gap = 2.0
            avail = max(24.0, bar_w - pad_x * 2 - gap * (bars - 1))
            bw = avail / bars
            bh = max(8.0, h - 10.0)
            by = (h - bh) * 0.5
            p.setPen(Qt.NoPen)
            for i in range(bars):
                thresh = (i + 0.4) / bars
                lit = self.active and self.level >= thresh
                if lit:
                    color = QColor("#f26d6d") if i >= 21 else QColor("#f5c258") if i >= 17 else QColor("#3fe4c8")
                else:
                    color = QColor(74, 224, 202, 34) if self.active else QColor(136, 176, 172, 24)
                bx = pad_x + i * (bw + gap)
                p.setBrush(color)
                p.drawRoundedRect(QRectF(bx, by, bw, bh), 1.5, 1.5)

            f = QFont(self.font())
            f.setPixelSize(11)
            f.setBold(self.active)
            p.setFont(f)
            p.setPen(QColor("#9bf6e8") if self.active else QColor("#8ba8a4"))
            caption = (
                f"{self.db_fs:5.1f} дБ · {int(round(self.level * 100))}%"
                if self.active
                else "Вход закрыт · -60.0 дБ"
            )
            p.drawText(
                QRectF(bar_w + 6.0, 0.0, text_w - 6.0, h),
                Qt.AlignVCenter | Qt.AlignRight,
                caption,
            )


class CompactCompanion(QWidget):
    expand_requested = Signal()
    collapse_requested = Signal()
    open_card_requested = Signal()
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
    position_changed = Signal(int, int)
    position_committed = Signal(int, int)
    spoken_mode_selected = Signal(str)
    behavior_selected = Signal(str)
    open_page_requested = Signal(str)
    hide_to_tray_requested = Signal()
    exit_requested = Signal()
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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SkynetCompactCompanion")
        self.setWindowTitle("SkynetVS · Спутник")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet(DESKTOP_QSS)

        self._workarea = QRect(0, 0, 1536, 816)
        self._collapsed = True
        self._tone = "normal"
        self._recording_active = False
        self._has_decision_idle = False
        self._dragging = False
        self._drag_origin = QPoint()
        self._win_origin = QPoint()
        self._moved = False
        self._approve_blocked = False
        self._rendered_decision_key: tuple[str, str, str] | None = None
        self.card_id = ""
        self._rendered_clarify_key: tuple | None = None
        self._dictation_uid = ""
        self._dictation_skill = ""
        self._rendered_quick_actions_key: tuple[tuple[str, str], ...] = ()
        self.quick_action_buttons: dict[str, QPushButton] = {}
        self._ptt_active: bool | None = None
        self._applied_style_key: tuple[bool, str] | None = None
        self._applied_mic_tone: str | None = None
        self._last_state: UIState | None = None
        self._orb_style: str = "salvation_ruby"
        self._stage_neural_bg: bool = True
        self._neural_phase: float = 0.0
        self._neural_activity: float = 0.08
        self._neural_tick_count: int = 0
        self._neural_timer = QTimer(self)
        self._neural_timer.setInterval(33)
        self._neural_timer.timeout.connect(self._on_neural_tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        self._root_layout = root

        # Card header (hidden when collapsed)
        self.head_bar = QWidget(self)
        hl = QHBoxLayout(self.head_bar)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(5)
        self.brand_label = QLabel("SkynetVS · Тихий режим", self.head_bar)
        self.brand_label.setStyleSheet("color:#82eedc;font-weight:600;font-size:12px;")
        self.brand_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.btn_voice = QPushButton("", self.head_bar)
        self.btn_voice.setObjectName("IconBtn")
        self.btn_voice.setFixedSize(28, 26)
        self.btn_voice.setIconSize(QSize(15, 15))
        self.btn_voice.setIcon(make_icon("mic_off", 15, "#85a6a2"))
        self.btn_voice.setAccessibleName("Дежурный микрофон")
        self.btn_voice.setToolTip("Включить / выключить голосовой режим")
        self.btn_spoken_mode = QPushButton("", self.head_bar)
        self.btn_spoken_mode.setObjectName("IconBtn")
        self.btn_spoken_mode.setFixedSize(28, 26)
        self.btn_spoken_mode.setIconSize(QSize(15, 15))
        self.btn_spoken_mode.setIcon(make_icon("speaker_off", 15, "#5c7a76"))
        self.btn_spoken_mode.setAccessibleName("Режим озвучивания")
        self.btn_spoken_mode.setToolTip("Озвучивание выключено")
        self.btn_collapse = QPushButton("", self.head_bar)
        self.btn_collapse.setObjectName("IconBtn")
        self.btn_collapse.setFixedSize(28, 26)
        self.btn_collapse.setIconSize(QSize(15, 15))
        self.btn_collapse.setIcon(make_icon("chevron_down", 15, "#d6ebe7"))
        self.btn_collapse.setAccessibleName("Свернуть в сферу")
        self.btn_collapse.setToolTip("Свернуть в сферу (сохраняет черновик и план)")
        self.btn_expand = QPushButton("", self.head_bar)
        self.btn_expand.setObjectName("IconBtn")
        self.btn_expand.setFixedSize(28, 26)
        self.btn_expand.setIconSize(QSize(14, 14))
        self.btn_expand.setIcon(make_icon("expand", 14, "#d6ebe7"))
        self.btn_expand.setAccessibleName("Развернуть окно")
        self.btn_expand.setToolTip("Открыть развёрнутое окно SkynetVS")
        hl.addWidget(self.brand_label, 1)
        hl.addWidget(self.btn_voice)
        hl.addWidget(self.btn_spoken_mode)
        hl.addWidget(self.btn_collapse)
        hl.addWidget(self.btn_expand)
        root.addWidget(self.head_bar)

        # Orb stage (switches vertical <-> horizontal tight on short screens!)
        self.orb_stage = QWidget(self)
        self.orb_stage_layout = QVBoxLayout(self.orb_stage)
        self.orb_stage_layout.setContentsMargins(0, 0, 0, 0)
        self.orb_stage_layout.setSpacing(4)
        self.orb_stage_layout.setAlignment(Qt.AlignCenter)

        self.orb_slot = QWidget(self.orb_stage)
        self.orb_slot_layout = QHBoxLayout(self.orb_slot)
        self.orb_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.orb_slot_layout.setAlignment(Qt.AlignCenter)

        self.state_meta = QWidget(self.orb_stage)
        ml = QVBoxLayout(self.state_meta)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(3)
        self.core_label = QLabel("Покой", self.state_meta)
        self.core_label.setAlignment(Qt.AlignCenter)
        self.core_label.setStyleSheet("font-weight:600;font-size:13px;")
        self.mic_pill = QLabel("Микрофон выключен", self.state_meta)
        self.mic_pill.setObjectName("StatusPill")
        self.mic_pill.setAlignment(Qt.AlignCenter)
        self.mic_meter = MicLevelMeter(self.state_meta, detailed=False)
        mic_row = QHBoxLayout()
        mic_row.setContentsMargins(0, 0, 0, 0)
        mic_row.setSpacing(5)
        mic_row.addStretch(1)
        mic_row.addWidget(self.mic_pill)
        mic_row.addWidget(self.mic_meter)
        mic_row.addStretch(1)
        # Decision badge (independent of actual VoiceState / speech!)
        self.decision_pill = QLabel("Ожидает решения", self.state_meta)
        self.decision_pill.setObjectName("StatusPill")
        self.decision_pill.setAlignment(Qt.AlignCenter)
        self.decision_pill.setStyleSheet(
            "background-color: rgba(240, 179, 71, 40); border: 1px solid rgba(240, 179, 71, 150); color: #ffe0a3;"
        )
        self.decision_pill.hide()
        ml.addWidget(self.core_label)
        ml.addLayout(mic_row)
        ml.addWidget(self.decision_pill)

        self.orb_stage_layout.addWidget(self.orb_slot, 0, Qt.AlignCenter)
        self.orb_stage_layout.addWidget(self.state_meta)
        root.addWidget(self.orb_stage)

        # Independent Recording indicator pill (when active)
        self.rec_bar = QFrame(self)
        self.rec_bar.setObjectName("RecBar")
        rbl = QHBoxLayout(self.rec_bar)
        rbl.setContentsMargins(8, 3, 6, 3)
        rbl.setSpacing(6)
        self.rec_label = QLabel("● Запись экрана", self.rec_bar)
        self.rec_label.setStyleSheet("color:#ffdce0;font-weight:600;font-size:11px;")
        self.btn_stop_rec = QPushButton("Стоп", self.rec_bar)
        self.btn_stop_rec.setObjectName("DangerBtn")
        self.btn_stop_rec.setFixedHeight(22)
        rbl.addWidget(self.rec_label, 1)
        rbl.addWidget(self.btn_stop_rec)
        root.addWidget(self.rec_bar)

        # Persistent mic warning banner
        self.warning_banner = QFrame(self)
        self.warning_banner.setObjectName("WarningBanner")
        wbl = QVBoxLayout(self.warning_banner)
        wbl.setContentsMargins(8, 5, 8, 5)
        self.warning_label = QLabel("", self.warning_banner)
        self.warning_label.setObjectName("WarningText")
        self.warning_label.setWordWrap(True)
        wbl.addWidget(self.warning_label)
        root.addWidget(self.warning_banner)

        # Inline background operation waiting bar (hidden by default)
        self.waiting_bar = QFrame(self)
        self.waiting_bar.setObjectName("ClarifyCard")
        wgl = QVBoxLayout(self.waiting_bar)
        wgl.setContentsMargins(7, 5, 7, 5)
        wgl.setSpacing(4)
        self.waiting_label_widget = QLabel("", self.waiting_bar)
        self.waiting_label_widget.setTextFormat(Qt.PlainText)
        self.waiting_label_widget.setWordWrap(True)
        self.waiting_label_widget.setStyleSheet("color:#b6f2fa;font-weight:600;font-size:11px;")
        self.btn_cancel_background = QPushButton("Отменить операцию", self.waiting_bar)
        self.btn_cancel_background.setObjectName("DangerBtn")
        self.btn_cancel_background.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        wgl.addWidget(self.waiting_label_widget)
        wgl.addWidget(self.btn_cancel_background)
        self.waiting_bar.hide()
        root.addWidget(self.waiting_bar)

        # Latest result preview (compact, scrollable)
        self.result_view = QPlainTextEdit(self)
        self.result_view.setReadOnly(True)
        self.result_view.setMinimumHeight(44)
        self.result_view.setMaximumHeight(92)
        root.addWidget(self.result_view, 1)

        # Inline Tier 1 quick actions bar (hidden by default)
        self.quick_actions_bar = QFrame(self)
        self.quick_actions_bar.setStyleSheet("QFrame {background: transparent; border: none;}")
        self.quick_actions_layout = QGridLayout(self.quick_actions_bar)
        self.quick_actions_layout.setContentsMargins(0, 0, 0, 0)
        self.quick_actions_layout.setSpacing(5)
        self.quick_actions_bar.hide()
        root.addWidget(self.quick_actions_bar)

        # Inline voice suggestion bar (hidden by default)
        self.suggestion_bar = QFrame(self)
        self.suggestion_bar.setObjectName("SuggestionBar")
        sgl = QVBoxLayout(self.suggestion_bar)
        sgl.setContentsMargins(7, 5, 7, 5)
        sgl.setSpacing(4)
        sg_top = QHBoxLayout()
        sg_top.setSpacing(4)
        self.suggestion_label = QLabel("", self.suggestion_bar)
        self.suggestion_label.setTextFormat(Qt.PlainText)
        self.suggestion_label.setWordWrap(True)
        self.suggestion_label.setStyleSheet("color:#ffe8bc;font-size:11px;border:none;background:transparent;")
        self.btn_suggestion_dismiss = QPushButton("", self.suggestion_bar)
        self.btn_suggestion_dismiss.setObjectName("IconBtn")
        self.btn_suggestion_dismiss.setFixedSize(22, 20)
        self.btn_suggestion_dismiss.setIconSize(QSize(12, 12))
        self.btn_suggestion_dismiss.setIcon(make_icon("close", 12, "#ffe8bc"))
        self.btn_suggestion_dismiss.setAccessibleName("Скрыть подсказку")
        self.btn_suggestion_dismiss.setToolTip("Скрыть подсказку")
        sg_top.addWidget(self.suggestion_label, 1)
        sg_top.addWidget(self.btn_suggestion_dismiss)
        sg_row1 = QHBoxLayout()
        sg_row1.setSpacing(5)
        self.btn_suggestion_run = QPushButton("Выполнить вариант", self.suggestion_bar)
        self.btn_suggestion_run.setObjectName("PrimaryBtn")
        self.btn_suggestion_run.setStyleSheet("padding: 4px 6px; font-size: 11px;")
        self.btn_suggestion_edit = QPushButton("В строку ввода", self.suggestion_bar)
        self.btn_suggestion_edit.setIconSize(QSize(12, 12))
        self.btn_suggestion_edit.setIcon(make_icon("edit", 12, "#eaf4f2"))
        self.btn_suggestion_edit.setStyleSheet("padding: 4px 6px; font-size: 11px;")
        sg_row1.addWidget(self.btn_suggestion_run, 1)
        sg_row1.addWidget(self.btn_suggestion_edit, 1)
        self.btn_suggestion_teach = QPushButton("Обучить на этой фразе", self.suggestion_bar)
        self.btn_suggestion_teach.setObjectName("TeachPhraseBtn")
        sgl.addLayout(sg_top)
        sgl.addLayout(sg_row1)
        sgl.addWidget(self.btn_suggestion_teach)
        self.suggestion_bar.hide()
        root.addWidget(self.suggestion_bar)

        # Decision / Clarification Card
        self.decision_card = QFrame(self)
        self.decision_card.setObjectName("DecisionCard")
        dcl = QVBoxLayout(self.decision_card)
        dcl.setContentsMargins(8, 6, 8, 7)
        dcl.setSpacing(5)

        d_head = QHBoxLayout()
        self.decision_title = QLabel("Подтверждение действия", self.decision_card)
        self.decision_title.setStyleSheet("color:#ffd27a;font-weight:600;font-size:11px;")
        self.btn_full_decision = QPushButton("Полный вид", self.decision_card)
        self.btn_full_decision.setIconSize(QSize(12, 12))
        self.btn_full_decision.setIcon(make_icon("expand", 12, "#eaf4f2"))
        self.btn_full_decision.setFixedHeight(24)
        d_head.addWidget(self.decision_title, 1)
        d_head.addWidget(self.btn_full_decision)
        dcl.addLayout(d_head)

        # Blocked second request notice inside compact decision
        self.blocked_notice = QFrame(self.decision_card)
        self.blocked_notice.setObjectName("BlockedNotice")
        bnl = QVBoxLayout(self.blocked_notice)
        bnl.setContentsMargins(7, 5, 7, 5)
        bnl.setSpacing(4)
        self.blocked_label = QLabel("", self.blocked_notice)
        self.blocked_label.setWordWrap(True)
        self.blocked_label.setStyleSheet("color:#ffe9c2;font-size:11px;")
        bn_row = QHBoxLayout()
        self.btn_return_plan = QPushButton("Вернуться к плану", self.blocked_notice)
        self.btn_cancel_first = QPushButton("Отменить прежний", self.blocked_notice)
        self.btn_cancel_first.setObjectName("DangerBtn")
        bn_row.addWidget(self.btn_return_plan)
        bn_row.addWidget(self.btn_cancel_first)
        bnl.addWidget(self.blocked_label)
        bnl.addLayout(bn_row)
        dcl.addWidget(self.blocked_notice)

        self.target_view = QPlainTextEdit(self.decision_card)
        self.target_view.setObjectName("TargetView")
        self.target_view.setReadOnly(True)
        self.target_view.setMaximumHeight(112)
        dcl.addWidget(self.target_view)

        self.tail_chip = QLabel("", self.decision_card)
        self.tail_chip.setObjectName("TailChip")
        self.tail_chip.setWordWrap(True)
        dcl.addWidget(self.tail_chip)

        self.params_label = QLabel("", self.decision_card)
        self.params_label.setWordWrap(True)
        self.params_label.setStyleSheet("color:#f3d8a4;font-size:11px;")
        dcl.addWidget(self.params_label)

        # Clarification quick-option buttons container (adaptive grid: 1 row when fits, 2-col wrap on wide fonts!)
        self.clarify_opts_box = QWidget(self.decision_card)
        self.clarify_opts_layout = QGridLayout(self.clarify_opts_box)
        self.clarify_opts_layout.setContentsMargins(0, 0, 0, 0)
        self.clarify_opts_layout.setSpacing(5)
        dcl.addWidget(self.clarify_opts_box)

        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        self.btn_approve = QPushButton("Принять", self.decision_card)
        self.btn_approve.setObjectName("ApproveBtn")
        self.btn_reject = QPushButton("Отменить", self.decision_card)
        self.btn_dismiss_clarify = QPushButton("Сбросить вопрос", self.decision_card)
        act_row.addWidget(self.btn_approve, 1)
        act_row.addWidget(self.btn_reject, 1)
        act_row.addWidget(self.btn_dismiss_clarify, 1)
        dcl.addLayout(act_row)

        self.btn_edit_in_input = QPushButton("В строку ввода", self.decision_card)
        self.btn_edit_in_input.setIconSize(QSize(12, 12))
        self.btn_edit_in_input.setIcon(make_icon("edit", 12, "#eaf4f2"))
        self.btn_edit_in_input.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        self.btn_edit_in_input.setToolTip(
            "Отменить текущее подтверждение и вернуть команду в строку ввода для правки"
        )
        self.btn_edit_in_input.hide()
        dcl.addWidget(self.btn_edit_in_input)
        root.addWidget(self.decision_card)

        # Inline Dictation Preview Card (hidden by default)
        self.dictation_card = QFrame(self)
        self.dictation_card.setObjectName("ClarifyCard")
        dkl = QVBoxLayout(self.dictation_card)
        dkl.setContentsMargins(8, 6, 8, 6)
        dkl.setSpacing(5)
        self.dictation_title = QLabel("Предпросмотр диктовки", self.dictation_card)
        self.dictation_title.setTextFormat(Qt.PlainText)
        self.dictation_title.setWordWrap(True)
        self.dictation_title.setStyleSheet("color:#8be6f5;font-weight:600;font-size:11px;")
        self.dictation_edit = QLineEdit(self.dictation_card)
        self.dictation_edit.setPlaceholderText("Текст для вставки в поле…")
        dk_row = QHBoxLayout()
        dk_row.setSpacing(6)
        self.btn_dictation_insert = QPushButton("Вставить", self.dictation_card)
        self.btn_dictation_insert.setObjectName("PrimaryBtn")
        self.btn_dictation_insert.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        self.btn_dictation_cancel = QPushButton("Отмена", self.dictation_card)
        self.btn_dictation_cancel.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        dk_row.addWidget(self.btn_dictation_insert, 1)
        dk_row.addWidget(self.btn_dictation_cancel, 1)
        dkl.addWidget(self.dictation_title)
        dkl.addWidget(self.dictation_edit)
        dkl.addLayout(dk_row)
        self.dictation_card.hide()
        root.addWidget(self.dictation_card)

        # Footer: Command input + Interrupt + Voice toggle
        self.footer_box = QWidget(self)
        fl = QHBoxLayout(self.footer_box)
        fl.setContentsMargins(0, 2, 0, 0)
        fl.setSpacing(5)
        self.cmd_input = QLineEdit(self.footer_box)
        self.btn_ptt = QPushButton("", self.footer_box)
        self.btn_ptt.setObjectName("IconBtn")
        self.btn_ptt.setFixedSize(30, 29)
        self.btn_ptt.setIconSize(QSize(15, 15))
        self.btn_ptt.setIcon(make_icon("mic", 15, "#d6ebe7"))
        self.btn_ptt.setProperty("pttActive", False)
        self.btn_ptt.setAccessibleName("Голосовая команда")
        self.btn_ptt.setToolTip("Разовый голосовой ввод (Ctrl+Space)")
        self.btn_send = QPushButton("", self.footer_box)
        self.btn_send.setObjectName("PrimaryBtn")
        self.btn_send.setStyleSheet("padding: 0px;")
        self.btn_send.setFixedSize(30, 29)
        self.btn_send.setIconSize(QSize(14, 14))
        self.btn_send.setIcon(make_icon("send", 14, "#041614"))
        self.btn_send.setAccessibleName("Отправить")
        self.btn_send.setToolTip("Отправить команду (Enter)")
        self.btn_interrupt = QPushButton("", self.footer_box)
        self.btn_interrupt.setObjectName("DangerBtn")
        self.btn_interrupt.setStyleSheet("padding: 0px;")
        self.btn_interrupt.setFixedSize(30, 29)
        self.btn_interrupt.setIconSize(QSize(13, 13))
        self.btn_interrupt.setIcon(make_icon("stop", 13, "#ffc5cc"))
        self.btn_interrupt.setAccessibleName("Прервать озвучивание")
        self.btn_interrupt.setToolTip("Прервать озвучивание")
        fl.addWidget(self.cmd_input, 1)
        fl.addWidget(self.btn_ptt)
        fl.addWidget(self.btn_send)
        fl.addWidget(self.btn_interrupt)
        root.addWidget(self.footer_box)

        # Wire signals
        self.btn_expand.clicked.connect(self.expand_requested)
        self.btn_full_decision.clicked.connect(self.expand_requested)
        self.btn_collapse.clicked.connect(self.collapse_requested)
        self.btn_spoken_mode.clicked.connect(self.spoken_mode_cycle_requested)
        self.btn_ptt.clicked.connect(self.push_to_talk_requested)
        self.ptt_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
        self.ptt_shortcut.setContext(Qt.WindowShortcut)
        self.ptt_shortcut.activated.connect(self.push_to_talk_requested)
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
        self.btn_interrupt.clicked.connect(self.interrupt_requested)
        self.btn_voice.clicked.connect(self.toggle_voice_requested)
        self.btn_stop_rec.clicked.connect(self.stop_recording_requested)

        install_ru_context_menu_tree(self)
        apply_pointing_hand_cursors(self)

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

    def set_workarea(self, rect: QRect) -> None:
        self._workarea = QRect(rect)

    def mount_orb(self, orb_widget: QWidget) -> None:
        if orb_widget.parent() is not self.orb_slot:
            orb_widget.setParent(self.orb_slot)
            self.orb_slot_layout.addWidget(orb_widget, 0, Qt.AlignCenter)
            orb_widget.show()

    def target_orb_size(self, state: UIState) -> int:
        if not state.compact_expanded:
            return 56 if state.recording_active else 68
        tight = self._workarea.height() <= 560 and (
            state.has_active_decision()
            or state.pending_clarification is not None
            or state.has_mic_warning()
            or getattr(state, "pending_dictation", None) is not None
            or getattr(state, "voice_suggestion", None) is not None
            or bool(getattr(state, "waiting_label", ""))
        )
        if tight:
            return 42
        return 78 if self._workarea.height() <= 560 else 96

    def _sync_neural_timer(self) -> None:
        want = bool(self.isVisible() and not self._collapsed and self._stage_neural_bg)
        if want:
            if not self._neural_timer.isActive():
                self._neural_timer.start()
        elif self._neural_timer.isActive():
            self._neural_timer.stop()

    def _on_neural_tick(self) -> None:
        if not (self.isVisible() and not self._collapsed and self._stage_neural_bg):
            self._neural_timer.stop()
            return
        speed = 0.42 + self._neural_activity * 1.45
        self._neural_phase = (self._neural_phase + 0.033 * speed) % 10000.0
        self._neural_tick_count += 1
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_neural_timer()

    def hideEvent(self, event) -> None:
        if self._neural_timer.isActive():
            self._neural_timer.stop()
        super().hideEvent(event)

    def _collect_compact_readability_rects(self) -> list[QRectF]:
        """Collect visible text/button widgets (+3 px pad) for compact neural Readability Mask."""
        rects: list[QRectF] = []
        widgets = (
            self.head_bar,
            self.state_meta,
            self.result_view,
            self.decision_card,
            self.suggestion_bar,
            self.dictation_card,
            self.quick_actions_bar,
            self.waiting_bar,
            self.warning_banner,
            self.rec_bar,
            self.footer_box,
        )
        for widget in widgets:
            if widget is None or not widget.isVisible() or widget.width() <= 0 or widget.height() <= 0:
                continue
            tl = widget.mapTo(self, QPoint(0, 0))
            rects.append(
                QRectF(float(tl.x()), float(tl.y()), float(widget.width()), float(widget.height())).adjusted(
                    -3.0, -3.0, 3.0, 3.0
                )
            )
        return rects

    def _paint_compact_neural_backdrop(self, p: QPainter, w: float, h: float) -> None:
        """Render Mainframe radial neural pathways around the Orb inside the 324 px expanded card."""
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        act = max(0.0, min(1.0, float(self._neural_activity)))
        style = str(self._orb_style or "salvation_ruby")
        tone = str(self._tone or "normal")
        is_ruby = (style == "salvation_ruby") and (tone == "normal")

        if self.orb_slot.isVisible() and self.orb_slot.width() > 0 and self.orb_slot.height() > 0:
            orb_center = self.orb_slot.mapTo(self, self.orb_slot.rect().center())
            cx, cy = float(orb_center.x()), float(orb_center.y())
            orb_w = float(self.orb_slot.width())
        else:
            cx, cy = w * 0.5, min(h * 0.30, 92.0)
            orb_w = 96.0
        r_anchor = max(34.0, orb_w * 0.48)

        # 1. Palette synchronized with orb_style & semantic tone
        if tone in ("confirm", "unknown"):
            axon_rgb = (232, 174, 72)
            pulse_outer_rgb = (255, 212, 118)
            pulse_inner_rgb = (255, 224, 148)
        elif tone == "error":
            axon_rgb = (224, 94, 102)
            pulse_outer_rgb = (255, 148, 152)
            pulse_inner_rgb = (255, 172, 176)
        elif style == "synaptic_emerald":
            axon_rgb = (78, 224, 168)
            pulse_outer_rgb = (142, 252, 204)
            pulse_inner_rgb = (112, 245, 186)
        elif style == "classic_mist":
            axon_rgb = (132, 196, 214)
            pulse_outer_rgb = (188, 232, 244)
            pulse_inner_rgb = (176, 224, 238)
        else:
            # salvation_ruby default
            axon_rgb = (86, 218, 206)
            pulse_outer_rgb = (144, 250, 236)
            pulse_inner_rgb = (255, 122, 146)

        # 2. Delicate warm ruby radial halo behind Orb for salvation_ruby (normal tone)
        if is_ruby:
            ruby_r = max(46.0, orb_w * 0.62)
            rhaze = QRadialGradient(cx, cy, ruby_r)
            rhaze.setColorAt(0.0, QColor(154, 28, 50, int(round(30 + act * 18))))
            rhaze.setColorAt(0.55, QColor(98, 18, 36, 12))
            rhaze.setColorAt(1.0, QColor(20, 8, 14, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(rhaze)
            p.drawEllipse(QPointF(cx, cy), ruby_r, ruby_r)
        elif tone == "normal" and style == "synaptic_emerald":
            em_r = max(44.0, orb_w * 0.56)
            ehaze = QRadialGradient(cx, cy, em_r)
            ehaze.setColorAt(0.0, QColor(24, 148, 108, int(round(20 + act * 14))))
            ehaze.setColorAt(0.6, QColor(16, 92, 70, 8))
            ehaze.setColorAt(1.0, QColor(10, 24, 20, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(ehaze)
            p.drawEllipse(QPointF(cx, cy), em_r, em_r)

        # 3. Node positions for 324 px card (6 circular roots + wing relays + 2 hubs + side-margin branches)
        left_inner = max(14.0, cx - r_anchor - 4.0)
        left_outer = 10.0
        left_span = max(12.0, left_inner - left_outer)
        right_inner = min(w - 14.0, cx + r_anchor + 4.0)
        right_outer = w - 10.0
        right_span = max(12.0, right_outer - right_inner)
        y_desc_start = min(h - 24.0, cy + r_anchor * 0.85)
        y_desc_span = max(20.0, (h - 14.0) - y_desc_start)
        phase = self._neural_phase

        pts: list[QPointF] = []
        for idx, (side, pa_val, pb_val, is_hub, _hr, tier) in enumerate(_COMPACT_NEURAL_NODES):
            if tier == 0:
                ang = radians(pa_val)
                px = cx + cos(ang) * r_anchor
                py = cy + sin(ang) * r_anchor
                pts.append(QPointF(px, py))
            elif tier == 1:
                px = (left_inner - pa_val * left_span) if side < 0 else (right_inner + pa_val * right_span)
                py = max(10.0, min(h - 12.0, cy + pb_val * r_anchor))
                px += sin(phase * 0.55 + idx * 1.37) * 1.1
                py += cos(phase * 0.47 + idx * 1.91) * 1.1
                pts.append(QPointF(px, py))
            else:
                px = (left_inner - pa_val * left_span) if side < 0 else (right_inner + pa_val * right_span)
                if is_hub:
                    py = max(16.0, min(h - 16.0, cy + pb_val))
                else:
                    py = max(12.0, min(h - 10.0, y_desc_start + pb_val * y_desc_span))
                px += sin(phase * 0.50 + idx * 1.41) * 1.0
                py += cos(phase * 0.43 + idx * 1.73) * 1.0
                pts.append(QPointF(px, py))

        read_rects = self._collect_compact_readability_rects()

        # 4. Single subtle upper inter-hemisphere orbital bridge curving above the Orb
        b_start = QPointF(max(8.0, cx - r_anchor - 8.0), max(8.0, cy - r_anchor * 0.72))
        b_ctrl = QPointF(cx, max(6.0, cy - r_anchor - 14.0))
        b_end = QPointF(min(w - 8.0, cx + r_anchor + 8.0), max(8.0, cy - r_anchor * 0.72))
        b_box = QRectF(
            b_start.x(),
            min(b_start.y(), b_ctrl.y()),
            max(1.0, b_end.x() - b_start.x()),
            abs(b_start.y() - b_ctrl.y()) + 2.0,
        )
        b_alpha = 7 if any(r.intersects(b_box) for r in read_rects) else 15
        bpen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], b_alpha), 0.9)
        bpen.setCapStyle(Qt.RoundCap)
        p.setPen(bpen)
        p.setBrush(Qt.NoBrush)
        bpath = QPainterPath(b_start)
        bpath.quadTo(b_ctrl, b_end)
        p.drawPath(bpath)

        # 5. Outward axons + traveling synaptic pulses with Readability Mask (alpha <= 8 over text/controls)
        for e_idx, (i, j, off, has_pulse) in enumerate(_COMPACT_NEURAL_EDGES):
            tier_i = _COMPACT_NEURAL_NODES[i][5]
            tier_j = _COMPACT_NEURAL_NODES[j][5]
            base_a = 38 if (tier_i == 0 and tier_j <= 1) else (31 if tier_i <= 1 else 24)
            alpha = min(44, max(22, int(round(base_a + act * 7))))
            p1, p2 = pts[i], pts[j]

            intersects_card = any(_segment_intersects_rect(p1, p2, r) for r in read_rects)
            draw_alpha = min(alpha, 8) if intersects_card else alpha
            pen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], draw_alpha), 0.95)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawLine(p1, p2)

            if has_pulse:
                u = (phase * (0.30 + (e_idx % 4) * 0.06) + off) % 1.0
                env = sin(u * pi)
                if env > 0.08:
                    qx = p1.x() + (p2.x() - p1.x()) * u
                    qy = p1.y() + (p2.y() - p1.y()) * u
                    qpt = QPointF(qx, qy)
                    if not any(r.contains(qpt) for r in read_rects):
                        prgb = pulse_inner_rgb if (tier_i == 0 and is_ruby) else pulse_outer_rgb
                        prad = 1.3 + 0.55 * act
                        pa = int(round((84 + 110 * act) * env))
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(prgb[0], prgb[1], prgb[2], max(20, min(195, pa // 3))))
                        p.drawEllipse(qpt, prad * 2.0, prad * 2.0)
                        p.setBrush(QColor(prgb[0], prgb[1], prgb[2], max(36, min(230, pa))))
                        p.drawEllipse(qpt, prad, prad)

        # 6. Regular nodes & 2 slowly rotating 7-vertex geodesic mini-hubs (hub_r ≈ 6.2 px)
        hub_idx = 0
        for idx, (_side, _pa, _pb, is_hub, hub_r, tier) in enumerate(_COMPACT_NEURAL_NODES):
            pt = pts[idx]
            in_card = any(r.contains(pt) for r in read_rects)
            if not is_hub:
                if in_card:
                    continue
                node_rgb = pulse_inner_rgb if (tier == 0 and is_ruby) else axon_rgb
                na = int(round((56 if tier == 0 else 44) + act * 28))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(node_rgb[0], node_rgb[1], node_rgb[2], min(145, na)))
                p.drawEllipse(pt, 1.65 if tier == 0 else 1.3, 1.65 if tier == 0 else 1.3)
                continue

            ang0 = phase * (0.36 + 0.06 * hub_idx) + hub_idx * 1.57
            hub_idx += 1
            ring_pts: list[QPointF] = []
            for k in range(6):
                a = ang0 + k * (pi / 3.0)
                rx = cos(a) * hub_r
                ry = sin(a) * hub_r * 0.82
                ring_pts.append(QPointF(pt.x() + rx, pt.y() + ry))

            dim_scale = 0.25 if in_card else 1.0
            hpen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], int(round((40 + act * 24) * dim_scale))), 0.8)
            p.setPen(hpen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(pt, hub_r * 1.18, hub_r * 1.18)

            gpen = QPen(QColor(axon_rgb[0], axon_rgb[1], axon_rgb[2], int(round((52 + act * 28) * dim_scale))), 0.8)
            p.setPen(gpen)
            for k in range(6):
                p.drawLine(ring_pts[k], ring_pts[(k + 1) % 6])
                p.drawLine(pt, ring_pts[k])
                if k < 3:
                    p.drawLine(ring_pts[k], ring_pts[(k + 2) % 6])

            p.setPen(Qt.NoPen)
            p.setBrush(
                QColor(
                    pulse_outer_rgb[0],
                    pulse_outer_rgb[1],
                    pulse_outer_rgb[2],
                    int(round((98 + act * 55) * dim_scale)),
                )
            )
            for rp in ring_pts:
                p.drawEllipse(rp, 1.15, 1.15)
            c_rgb = pulse_inner_rgb if is_ruby else pulse_outer_rgb
            p.setBrush(QColor(c_rgb[0], c_rgb[1], c_rgb[2], int(round((145 + act * 65) * dim_scale))))
            p.drawEllipse(pt, 1.85, 1.85)

        p.restore()

    def paintEvent(self, event) -> None:
        w, h = float(self.width()), float(self.height())
        if w <= 0.0 or h <= 0.0:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing, True)
            if self._collapsed and not self._recording_active:
                # Invisible circular hit-disk inside the 3D sphere for reliable Win32 WS_EX_LAYERED hit-testing.
                # All corners and pixels outside the sphere stay strictly transparent (alpha == 0).
                cx, cy = w * 0.5, h * 0.5
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(8, 14, 22, 3))
                p.drawEllipse(QRectF(cx - 27.0, cy - 27.0, 54.0, 54.0))
                if self._has_decision_idle:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(245, 179, 66, 150), 1.4))
                    p.drawEllipse(QRectF(cx - 32.0, cy - 32.0, 64.0, 64.0))
                return

            border_col, border_w = {
                "confirm": (QColor(245, 179, 66, 195), 1.4),
                "error": (QColor(239, 99, 99, 195), 1.4),
                "unknown": (QColor(248, 168, 56, 220), 1.5),
            }.get(self._tone, (QColor(126, 194, 186, 78), 1.1))

            if self._collapsed:
                p.setBrush(QColor(11, 18, 27, 250))
                p.setPen(QPen(border_col, border_w))
                p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 16.0, 16.0)
                return

            # Expanded 324 px card: fill -> clipped Mainframe neural pathways -> crisp outer border
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(11, 18, 27, 250))
            p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 16.0, 16.0)
            if self._stage_neural_bg:
                p.save()
                clip_path = QPainterPath()
                clip_path.addRoundedRect(QRectF(1.5, 1.5, w - 3.0, h - 3.0), 15.5, 15.5)
                p.setClipPath(clip_path)
                self._paint_compact_neural_backdrop(p, w, h)
                p.restore()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(border_col, border_w))
            p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 16.0, 16.0)

    def update_mic_level(self, level: float, db_fs: float, *, active: bool) -> None:
        self.mic_meter.set_reading(level, db_fs, active=active)

    def apply_state(self, state: UIState, anchor: tuple[int, int]) -> None:
        self._last_state = state
        self.card_id = state.card_id()
        vs = state.voice_state
        expanded = state.compact_expanded
        self._collapsed = not expanded

        tone = (
            "unknown"
            if state.has_mic_warning()
            else "confirm"
            if (vs.core == Core.CONFIRMING or (state.has_active_decision() and vs.core in (Core.IDLE, Core.STANDBY)))
            else "error"
            if vs.core == Core.ERROR or vs.mic == Mic.ERROR
            else "normal"
        )
        self._tone = tone
        self._recording_active = bool(state.recording_active)
        self._has_decision_idle = bool(state.has_active_decision() and vs.core == Core.IDLE)
        self._orb_style = str(getattr(state, "orb_style", "salvation_ruby") or "salvation_ruby")
        self._stage_neural_bg = bool(getattr(state, "stage_neural_bg", True))
        if vs.core == Core.SPEAKING:
            self._neural_activity = max(0.65, min(1.0, float(getattr(state, "speech_level", 0.0) or 0.0) * 1.15))
        elif vs.core in (Core.PROCESSING, Core.WAKING):
            self._neural_activity = 0.72
        elif vs.core == Core.RECEIVING or vs.mic in (Mic.COMMAND, Mic.INTERRUPT):
            self._neural_activity = max(0.45, min(1.0, float(getattr(state, "mic_level", 0.0) or 0.0)))
        elif vs.core in (Core.CONFIRMING, Core.ERROR):
            self._neural_activity = 0.35
        elif vs.mic == Mic.ADDRESS:
            self._neural_activity = 0.20
        else:
            self._neural_activity = 0.08
        self._sync_neural_timer()
        style_key = (not expanded, tone)
        if style_key != self._applied_style_key:
            self._applied_style_key = style_key
            self.setProperty("collapsed", not expanded)
            self.setProperty("tone", tone)
            self.style().unpolish(self)
            self.style().polish(self)

        self.brand_label.setText(
            "SkynetVS · Тихий режим" if state.behavior.value == "B" else "SkynetVS · Автораскрытие"
        )
        spoken_mode = str(getattr(state, "spoken_mode", "off") or "off")
        if spoken_mode == "always":
            self.btn_spoken_mode.setIcon(make_icon("speaker_all", 15, "#7beadf"))
            self.btn_spoken_mode.setToolTip("Озвучивать все ответы (текст и голос)")
        elif spoken_mode == "voice_only":
            self.btn_spoken_mode.setIcon(make_icon("speaker_voice", 15, "#9ec4be"))
            self.btn_spoken_mode.setToolTip("Озвучивать только голосовые команды и уведомления")
        else:
            self.btn_spoken_mode.setIcon(make_icon("speaker_off", 15, "#5c7a76"))
            self.btn_spoken_mode.setToolTip("Озвучивание выключено")

        tight = self._workarea.height() <= 560
        self.core_label.setText(CORE_LABELS[vs.core])
        self.decision_pill.setVisible(expanded and state.has_active_decision() and not tight)
        self.result_view.setMinimumHeight(34 if tight else 44)
        self.result_view.setMaximumHeight(
            44 if (tight and state.has_active_decision()) else 52 if tight else 88
        )
        self.target_view.setMaximumHeight(72 if tight else 112)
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
        if mic_tone != self._applied_mic_tone:
            self._applied_mic_tone = mic_tone
            self.mic_pill.setProperty("micTone", mic_tone)
            self.mic_pill.style().unpolish(self.mic_pill)
            self.mic_pill.style().polish(self.mic_pill)
        self.update_mic_level(
            state.mic_level,
            state.mic_db,
            active=vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT),
        )

        # Toggle compact card sections (Recording bar stays visible even when collapsed!)
        self.head_bar.setVisible(expanded)
        self.state_meta.setVisible(expanded)
        self.rec_bar.setVisible(state.recording_active)
        if state.recording_active:
            mm, ss = divmod(state.recording_seconds, 60)
            self.rec_label.setText(
                f"● Запись · {mm:02d}:{ss:02d}" if not expanded else f"● Имитация записи · {mm:02d}:{ss:02d}"
            )

        warn_text = format_voice_warning(vs)
        self.warning_banner.setVisible(expanded and bool(warn_text))
        self.warning_label.setText(warn_text)

        waiting_text = str(getattr(state, "waiting_label", "") or "").strip()
        waiting_cancel = bool(getattr(state, "waiting_cancellable", False))
        self.waiting_bar.setVisible(expanded and bool(waiting_text))
        if waiting_text:
            self.waiting_label_widget.setText(waiting_text)
            self.btn_cancel_background.setVisible(waiting_cancel)
            self.btn_cancel_background.setEnabled(waiting_cancel)
        else:
            self.waiting_label_widget.setText("")
            self.btn_cancel_background.setVisible(False)
            self.btn_cancel_background.setEnabled(False)

        # Decision / Clarification / Dictation state (used to hide stale result_view while acting!)
        dec = state.pending_decision if state.has_active_decision() else None
        clar = state.pending_clarification if dec is None else None
        dict_item = getattr(state, "pending_dictation", None)
        hide_result_for_action = (dec is not None) or (clar is not None) or (dict_item is not None)

        self.result_view.setVisible(expanded and not hide_result_for_action)
        res_txt = (
            f"Вы: {state.last_user_text}\nСкайнет: {state.last_result_text}"
            if state.last_user_text
            else state.last_result_text
        )
        if self.result_view.toPlainText() != res_txt:
            self.result_view.setPlainText(res_txt)

        # Tier 1 inline quick actions (rebuild buttons only when action tuple changes!)
        raw_actions = list(getattr(state, "quick_actions", None) or ())
        qa_pairs = [(str(a.action_id), str(a.label)) for a in raw_actions]
        unread_cnt = int(getattr(state, "unread_count", 0) or 0)
        if unread_cnt > 0 and not any(aid == "ack_due" for aid, _lbl in qa_pairs):
            qa_pairs.insert(0, ("ack_due", "Понятно"))
        qa_key = tuple(qa_pairs)
        if qa_key != self._rendered_quick_actions_key:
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
                btns: list[QPushButton] = []
                for aid, label in qa_key:
                    btn = QPushButton(label, self.quick_actions_bar)
                    btn.setCursor(Qt.PointingHandCursor)
                    ico_kind = _QUICK_ACTION_ICONS.get(aid)
                    if ico_kind:
                        btn.setIconSize(QSize(12, 12))
                        btn.setIcon(make_icon(ico_kind, 12, "#d6ebe7"))
                    btn.setStyleSheet("padding: 4px 8px; font-size: 11px;")
                    btn.clicked.connect(lambda _c=False, a=aid: self.quick_action_requested.emit(a))
                    btns.append(btn)
                    self.quick_action_buttons[aid] = btn
                avail_w = min(CARD_WIDTH, self._workarea.width() - EDGE_PAD * 2) - 24
                sp = self.quick_actions_layout.spacing()
                hints = [b.sizeHint().width() for b in btns]
                if sum(hints) + sp * max(0, len(btns) - 1) <= avail_w:
                    cols = len(btns)
                else:
                    cols = 1
                for idx, btn in enumerate(btns):
                    self.quick_actions_layout.addWidget(btn, idx // cols, idx % cols)
        self.quick_actions_bar.setVisible(expanded and bool(qa_key))

        # Decision or Clarification block
        self.decision_card.setVisible(expanded and (dec is not None or clar is not None))

        # Inline voice suggestion bar
        sug = getattr(state, "voice_suggestion", None)
        show_sug = expanded and sug is not None and dec is None and clar is None
        self.suggestion_bar.setVisible(show_sug)
        if show_sug and sug is not None:
            rec_txt = str(getattr(sug, "recognized", "") or "").strip()
            sug_txt = str(getattr(sug, "suggestion", "") or "").strip()
            can_teach = bool(getattr(sug, "can_teach", False))
            if rec_txt and sug_txt:
                self.suggestion_label.setText(f"Распознано: «{rec_txt}» · Вариант: «{sug_txt}»")
            elif sug_txt:
                self.suggestion_label.setText(f"Вариант команды: «{sug_txt}»")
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

        # Rebuild clarification option buttons only when clarification changes (detach old immediately!)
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
            if clar is not None and clar.options:
                btns: list[QPushButton] = []
                for label, val in clar.options:
                    btn = QPushButton(label, self.clarify_opts_box)
                    btn.setObjectName("PrimaryBtn")
                    btn.setStyleSheet("padding: 4px 8px;")
                    btn.clicked.connect(lambda _c=False, v=val, uid=clar.nonce: self.clarify_option_requested.emit(v, uid))
                    btns.append(btn)
                avail_w = min(CARD_WIDTH, self._workarea.width() - EDGE_PAD * 2) - 40
                sp = self.clarify_opts_layout.spacing()
                hints = [b.sizeHint().width() for b in btns]
                if sum(hints) + sp * max(0, len(btns) - 1) <= avail_w:
                    cols = len(btns)
                elif max(hints) * 2 + sp <= avail_w:
                    cols = 2
                else:
                    cols = 1
                for idx, btn in enumerate(btns):
                    self.clarify_opts_layout.addWidget(btn, idx // cols, idx % cols)

        self._approve_blocked = False
        if dec is not None:
            self.decision_card.setObjectName("DecisionCard")
            self.decision_title.setText("Подтверждение действия")
            full_text = format_decision_target_text(dec.action_label, dec.target_full)
            dec_key = (dec.nonce, dec.action_label, dec.target_full)
            if dec_key != self._rendered_decision_key or self.target_view.toPlainText() != full_text:
                self._rendered_decision_key = dec_key
                self.target_view.setPlainText(full_text)
            self.blocked_notice.setVisible(bool(state.blocked_second_request))
            if state.blocked_second_request:
                self.blocked_label.setText(
                    "Второй запрос не отправлен: сначала завершите или отмените текущее решение. Черновик сохранён."
                )
            self.clarify_opts_box.setVisible(False)
            self.btn_approve.setVisible(True)
            self.btn_reject.setVisible(True)
            self.btn_edit_in_input.setVisible(True)
            self.btn_edit_in_input.setEnabled(not dec.resolved)
            self.btn_dismiss_clarify.setVisible(False)
            self.btn_reject.setEnabled(not dec.resolved)
            self.tail_chip.setVisible(False)
            self.params_label.setText(humanize_seconds_text(dec.params_text))
        elif clar is not None:
            self._rendered_decision_key = None
            self.decision_card.setObjectName("ClarifyCard")
            self.decision_title.setText("Уточнение команды")
            if self.target_view.toPlainText() != clar.prompt:
                self.target_view.setPlainText(clar.prompt)
            self.tail_chip.setVisible(False)
            self.blocked_notice.setVisible(False)
            self.params_label.setText(clar.hint or "Ответьте на уточнение или сбросьте вопрос без запуска.")
            self.btn_approve.setVisible(False)
            self.btn_reject.setVisible(False)
            self.btn_edit_in_input.setVisible(False)
            self.btn_edit_in_input.setEnabled(False)
            self.btn_dismiss_clarify.setVisible(True)
            self.clarify_opts_box.setVisible(bool(clar.options))
        else:
            self._rendered_decision_key = None
            self.btn_edit_in_input.setVisible(False)
            self.btn_edit_in_input.setEnabled(False)

        # Inline dictation preview card (never clobber user edits on 40 ms ticks!)
        self.dictation_card.setVisible(expanded and dict_item is not None)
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

        self.footer_box.setVisible(expanded)
        ptt_active = vs.mic == Mic.COMMAND
        if ptt_active != self._ptt_active:
            self._ptt_active = ptt_active
            self.btn_ptt.setText("")
            self.btn_ptt.setIcon(
                make_icon("stop", 13, "#041614") if ptt_active else make_icon("mic", 15, "#d6ebe7")
            )
            self.btn_ptt.setProperty("pttActive", ptt_active)
            self.btn_ptt.setObjectName("PrimaryBtn" if ptt_active else "IconBtn")
            self.btn_ptt.setStyleSheet("padding: 0px;" if ptt_active else "")
            self.btn_ptt.setToolTip(
                "Остановить голосовой ввод (Ctrl+Space)"
                if ptt_active
                else "Разовый голосовой ввод (Ctrl+Space)"
            )
            self.btn_ptt.style().unpolish(self.btn_ptt)
            self.btn_ptt.style().polish(self.btn_ptt)
        self.btn_interrupt.setVisible(vs.core == Core.SPEAKING)
        self.btn_interrupt.setEnabled(vs.core == Core.SPEAKING)
        self.btn_voice.setIcon(
            make_icon("mic", 15, "#6cf2dc") if state.voice_allowed else make_icon("mic_off", 15, "#85a6a2")
        )
        self.cmd_input.setPlaceholderText(format_compact_placeholder(vs, state.voice_allowed))
        if self.cmd_input.text() != state.draft_text:
            self.cmd_input.setText(state.draft_text)

        # Geometry strictly inside available workarea BEFORE reveal!
        wa = self._workarea
        if not expanded:
            if state.recording_active:
                self._root_layout.setContentsMargins(8, 6, 8, 6)
                rec_w, rec_h = 196, 108
                self.setFixedSize(rec_w, rec_h)
                x = max(wa.left() + EDGE_PAD, min(anchor[0] + ORB_COLLAPSED_SIDE - rec_w, wa.right() - rec_w - EDGE_PAD + 1))
                y = max(wa.top() + EDGE_PAD, min(anchor[1] + ORB_COLLAPSED_SIDE - rec_h, wa.bottom() - rec_h - EDGE_PAD + 1))
                self.move(x, y)
            else:
                margins = self._root_layout.contentsMargins()
                if margins.left() != 0 or margins.top() != 0 or margins.right() != 0 or margins.bottom() != 0:
                    self._root_layout.setContentsMargins(0, 0, 0, 0)
                collapsed_sz = QSize(ORB_COLLAPSED_SIDE, ORB_COLLAPSED_SIDE)
                if self.minimumSize() != collapsed_sz or self.maximumSize() != collapsed_sz:
                    self.setFixedSize(ORB_COLLAPSED_SIDE, ORB_COLLAPSED_SIDE)
                x = max(wa.left() + EDGE_PAD, min(anchor[0], wa.right() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1))
                y = max(wa.top() + EDGE_PAD, min(anchor[1], wa.bottom() - ORB_COLLAPSED_SIDE - EDGE_PAD + 1))
                if self.x() != x or self.y() != y:
                    self.move(x, y)
        else:
            tight = wa.height() <= 560
            self._root_layout.setContentsMargins(10, 8 if tight else 10, 10, 8 if tight else 10)
            max_h = max(260, wa.height() - EDGE_PAD * 2)
            card_w = min(CARD_WIDTH, wa.width() - EDGE_PAD * 2)
            self.setMinimumSize(card_w, 160)
            self.setMaximumSize(card_w, max_h)
            self.adjustSize()
            h = min(max_h, max(self.sizeHint().height(), 240))
            self.resize(card_w, h)
            self._root_layout.activate()

            # Check ACTUAL visual overflow in target_view (font- and DPI-independent!)
            if dec is not None:
                overflow = self._is_target_overflowing(card_w)
                self._approve_blocked = overflow
                self.btn_approve.setEnabled(not overflow and not dec.resolved)
                self.tail_chip.setVisible(overflow)
                if overflow:
                    self.tail_chip.setText(
                        f"Цель не помещается ({len(dec.target_full)} симв.) · окончание: «…{dec.target_full[-34:]}»"
                    )
                    self.params_label.setText(
                        "Полная цель обрезана в компактной карточке: откройте «Полный вид» для проверки перед подтверждением. Отмена доступна сразу."
                    )
                    self.btn_full_decision.setObjectName("PrimaryBtn")
                else:
                    self.params_label.setText(humanize_seconds_text(dec.params_text))
                    self.btn_full_decision.setObjectName("")
                self.btn_full_decision.style().unpolish(self.btn_full_decision)
                self.btn_full_decision.style().polish(self.btn_full_decision)
                self.adjustSize()
                h = min(max_h, max(self.sizeHint().height(), 240))
                self.resize(card_w, h)
                self._root_layout.activate()

            anchor_cx = anchor[0] + ORB_COLLAPSED_SIDE // 2
            anchor_cy = anchor[1] + ORB_COLLAPSED_SIDE // 2
            pref_x = (
                anchor[0] + ORB_COLLAPSED_SIDE - card_w
                if anchor_cx > wa.left() + wa.width() * 0.5
                else anchor[0]
            )
            pref_y = (
                anchor[1] + ORB_COLLAPSED_SIDE - h
                if anchor_cy > wa.top() + wa.height() * 0.55
                else anchor[1]
            )
            x = max(wa.left() + EDGE_PAD, min(pref_x, wa.right() - card_w - EDGE_PAD + 1))
            y = max(wa.top() + EDGE_PAD, min(pref_y, wa.bottom() - h - EDGE_PAD + 1))
            self.move(x, y)
        self.update()

    def _is_target_overflowing(self, card_w: int) -> bool:
        """True if ANY line of target_view overflows its visible viewport (real scrollbar/layout check)."""
        tv = self.target_view
        bar = tv.verticalScrollBar()
        if bar is not None and bar.maximum() > 0:
            return True
        doc = tv.document()
        vw = tv.viewport().width() if tv.viewport().width() > 40 else max(120, card_w - 44)
        doc.setTextWidth(vw)
        vh = tv.viewport().height() if tv.viewport().height() > 16 else tv.maximumHeight()
        line_h = max(12, tv.fontMetrics().lineSpacing())
        # QPlainTextEdit document().size().height() returns visual line count
        est_height = doc.size().height() * line_h
        if est_height > vh - 2:
            return True
        return bool(bar is not None and bar.maximum() > 0)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.decision_card.isVisible() and self.btn_reject.isVisible() and self.btn_reject.isEnabled():
            self.reject_requested.emit(self.card_id)
            event.accept()
            return
        super().keyPressEvent(event)

    @property
    def approve_blocked_in_compact(self) -> bool:
        return self._approve_blocked

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._moved = False
            self._drag_origin = event.globalPosition().toPoint()
            self._win_origin = self.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            delta = event.globalPosition().toPoint() - self._drag_origin
            if delta.manhattanLength() > 4:
                self._moved = True
            if self._moved:
                wa = self._workarea
                nx = max(wa.left() + EDGE_PAD, min(self._win_origin.x() + delta.x(), wa.right() - self.width() - EDGE_PAD + 1))
                ny = max(wa.top() + EDGE_PAD, min(self._win_origin.y() + delta.y(), wa.bottom() - self.height() - EDGE_PAD + 1))
                self.move(nx, ny)
                if self._collapsed:
                    self.position_changed.emit(nx, ny)
        super().mouseMoveEvent(event)

    def build_context_menu(self) -> QMenu:
        """Build the styled context menu for the compact sphere and card header."""
        menu = QMenu(self)
        state = self._last_state

        act_ptt = menu.addAction(make_icon("mic", 14, "#7ef5e2"), "Сказать команду (Push-to-Talk)")
        act_ptt.triggered.connect(lambda _c=False: self.push_to_talk_requested.emit())

        act_mic = menu.addAction("Дежурный микрофон")
        act_mic.setCheckable(True)
        act_mic.setChecked(bool(state.voice_allowed) if state is not None else False)
        act_mic.triggered.connect(lambda _c=False: self.toggle_voice_requested.emit())

        spoken_menu = menu.addMenu("Озвучивание ответов")
        spoken_group = QActionGroup(spoken_menu)
        spoken_group.setExclusive(True)
        cur_spoken = str(getattr(state, "spoken_mode", "off") or "off") if state is not None else "off"
        for label, mode in (
            ("Всегда", "always"),
            ("Только на голос", "voice_only"),
            ("Выключено", "off"),
        ):
            act = spoken_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(cur_spoken == mode)
            act.setData(mode)
            spoken_group.addAction(act)
            act.triggered.connect(lambda _c=False, m=mode: self.spoken_mode_selected.emit(m))

        behavior_menu = menu.addMenu("Режим спутника")
        behavior_group = QActionGroup(behavior_menu)
        behavior_group.setExclusive(True)
        cur_behavior = state.behavior.value if state is not None else "B"
        for label, code in (
            ("Тихий · Режим Б", "B"),
            ("Автораскрытие · Режим А", "A"),
        ):
            act = behavior_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(cur_behavior == code)
            act.setData(code)
            behavior_group.addAction(act)
            act.triggered.connect(lambda _c=False, c=code: self.behavior_selected.emit(c))

        act_rem = menu.addAction("Напоминания и таймер")
        act_rem.triggered.connect(lambda _c=False: self.open_page_requested.emit("reminders"))

        act_expand = menu.addAction("Открыть полное окно")
        act_expand.triggered.connect(lambda _c=False: self.expand_requested.emit())

        menu.addSeparator()

        act_hide = menu.addAction("Скрыть в трей")
        act_hide.triggered.connect(lambda _c=False: self.hide_to_tray_requested.emit())

        act_exit = menu.addAction("Выход")
        act_exit.triggered.connect(lambda _c=False: self.exit_requested.emit())

        return style_dark_menu(menu)

    def contextMenuEvent(self, event) -> None:
        if not self._collapsed:
            if not (self.head_bar.isVisible() and self.head_bar.geometry().contains(event.pos())):
                super().contextMenuEvent(event)
                return
        menu = self.build_context_menu()
        try:
            menu.exec(event.globalPos())
        finally:
            menu.deleteLater()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and event.button() == Qt.LeftButton:
            self._dragging = False
            if self._collapsed:
                if self._moved:
                    self.position_committed.emit(self.x(), self.y())
                else:
                    self.open_card_requested.emit()
            self._moved = False
        super().mouseReleaseEvent(event)
