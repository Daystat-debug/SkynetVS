"""Expanded SkynetVS Desktop 3.1 window with single left navigation and working 'Команды'.

Design & honesty rules:
- Hosts the SINGLE shared Orb (44 logical px) inside the persistent top header.
- One left navigation without duplicate top tabs.
- 'Команды' is fully wired to real Host/Console and VoiceState.
- Secondary sections not yet ported in Stage 3.1 ('Спросить Core', 'Обучение',
  'Напоминания', 'Окна и запись', 'Диагностика') are explicitly marked as staged
  for the next iteration rather than pretending to execute fake actions.
- 'Настройки' includes a minimal isolated save-feedback demonstration proving R40:
  saving settings never overwrites the header voice status or microphone warning.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.indication import Core, Mic
from .state import (
    CORE_LABELS,
    MIC_LABELS,
    UIState,
    format_placeholder,
    format_voice_warning,
)
from .theme import DESKTOP_QSS
from .card_events import bind_card
from .compact import MicLevelMeter


class _AttentionScrollArea(QScrollArea):
    """Bounded auto-sizing scroll container for active attention cards (never clips on 1280x552)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self._max_cap = 340
        self.setMaximumHeight(self._max_cap)

    def set_max_cap(self, cap: int) -> None:
        self._max_cap = max(80, int(cap))
        self.setMaximumHeight(self._max_cap)
        self.updateGeometry()

    def minimumSizeHint(self) -> QSize:
        sh = super().minimumSizeHint()
        return QSize(sh.width(), min(sh.height(), 60))

    def sizeHint(self) -> QSize:
        w = self.widget()
        if w is not None and w.layout() is not None:
            w.layout().activate()
            vp_w = self.viewport().width()
            if vp_w > 100 and w.hasHeightForWidth():
                content_h = w.heightForWidth(vp_w)
            else:
                content_h = w.sizeHint().height()
            h = min(self._max_cap, max(36, content_h + 4))
            return QSize(w.sizeHint().width(), h)
        return super().sizeHint()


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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SkynetExpandedWindow")
        self.setWindowTitle("SkynetVS · Desktop 3.1 (Лабораторный вход)")
        self.setStyleSheet(DESKTOP_QSS)
        self._workarea = QRect(0, 0, 1536, 816)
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
        self._close_handler = None
        self._production_mode = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Persistent Top Header (visible on ALL pages)
        self.header = QFrame(self)
        self.header.setObjectName("DeskHeader")
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(10, 6, 10, 6)
        hl.setSpacing(7)

        self.orb_slot = QWidget(self.header)
        self.orb_slot.setFixedSize(48, 48)
        self.orb_slot_layout = QHBoxLayout(self.orb_slot)
        self.orb_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.orb_slot_layout.setAlignment(Qt.AlignCenter)
        hl.addWidget(self.orb_slot)

        voice_col = QVBoxLayout()
        voice_col.setContentsMargins(0, 0, 0, 0)
        voice_col.setSpacing(2)
        top_status_row = QHBoxLayout()
        top_status_row.setSpacing(8)
        self.voice_title = QLabel("Покой", self.header)
        self.voice_title.setStyleSheet("font-size:13.5px;font-weight:600;")
        self.mic_pill = QLabel("Микрофон выключен", self.header)
        self.mic_pill.setObjectName("StatusPill")
        self.mic_meter = MicLevelMeter(self.header, detailed=False)
        self.perm_pill = QLabel("Голос выключен", self.header)
        self.perm_pill.setObjectName("StatusPill")
        self.decision_pill = QLabel("Ожидает решения", self.header)
        self.decision_pill.setObjectName("StatusPill")
        self.decision_pill.setStyleSheet(
            "background-color: rgba(240, 179, 71, 40); border: 1px solid rgba(240, 179, 71, 150); color: #ffe0a3;"
        )
        self.decision_pill.hide()
        top_status_row.addWidget(self.voice_title)
        top_status_row.addWidget(self.mic_pill)
        top_status_row.addWidget(self.mic_meter)
        top_status_row.addWidget(self.perm_pill)
        top_status_row.addWidget(self.decision_pill)
        top_status_row.addStretch(1)

        self.voice_sub = QLabel(
            "Текстовый ввод доступен всегда",
            self.header,
        )
        self.voice_sub.setObjectName("MutedNote")
        self.voice_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        voice_col.addLayout(top_status_row)
        voice_col.addWidget(self.voice_sub)
        hl.addLayout(voice_col, 1)

        # Independent Recording status & Stop button in header
        self.rec_bar = QFrame(self.header)
        self.rec_bar.setObjectName("RecBar")
        rbl = QHBoxLayout(self.rec_bar)
        rbl.setContentsMargins(9, 3, 6, 3)
        rbl.setSpacing(7)
        self.rec_label = QLabel("● Имитация записи · 00:00", self.rec_bar)
        self.rec_label.setStyleSheet("color:#ffdce0;font-weight:600;font-size:11.5px;")
        self.btn_stop_rec = QPushButton("Остановить запись", self.rec_bar)
        self.btn_stop_rec.setObjectName("DangerBtn")
        rbl.addWidget(self.rec_label)
        rbl.addWidget(self.btn_stop_rec)
        hl.addWidget(self.rec_bar)

        self.btn_interrupt = QPushButton("⏹ Прервать", self.header)
        self.btn_interrupt.setObjectName("DangerBtn")
        self.btn_interrupt.setEnabled(False)
        self.btn_interrupt.hide()
        self.btn_voice = QPushButton("🔇 Голос выкл.", self.header)
        self.btn_spoken_mode = QPushButton("🔇 Тихо", self.header)
        self.btn_spoken_mode.setToolTip("Озвучивание выключено")
        self.btn_spoken_mode.setStyleSheet("padding: 5px 8px; font-size: 11.5px;")
        self.btn_mode = QPushButton("Режим Б", self.header)
        self.btn_mode.setToolTip("Переключить поведение компактного спутника (Б · тихий / А · автораскрытие)")
        self.btn_mode.hide()
        self.btn_to_compact = QPushButton("↙ Компактно", self.header)
        self.btn_to_compact.setToolTip("Свернуть в компактную сферу на рабочем столе")
        hl.addWidget(self.btn_interrupt)
        hl.addWidget(self.btn_voice)
        hl.addWidget(self.btn_spoken_mode)
        hl.addWidget(self.btn_to_compact)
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
        root.addWidget(self.warning_banner)

        # 3. Body: Single Left Navigation + Page Stack
        body = QWidget(self)
        bl = QHBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)

        self.sidebar = QFrame(body)
        self.sidebar.setObjectName("DeskSidebar")
        self.sidebar.setFixedWidth(182)
        sbl = QVBoxLayout(self.sidebar)
        sbl.setContentsMargins(8, 10, 8, 10)
        sbl.setSpacing(4)

        cap1 = QLabel("ОСНОВНОЕ", self.sidebar)
        cap1.setObjectName("SectionCap")
        sbl.addWidget(cap1)

        self._nav_buttons: dict[str, QPushButton] = {}
        self._page_indices: dict[str, int] = {}
        self.stack = QStackedWidget(body)

        nav_spec = [
            ("commands", "Команды", True),
            ("chat", "Спросить Core · этап 3.2", False),
            ("learning", "Обучение · этап 3.2", False),
        ]
        for key, title, _ready in nav_spec:
            btn = self._add_nav_btn(sbl, key, title)
            self._nav_buttons[key] = btn

        sep = QFrame(self.sidebar)
        sep.setFixedHeight(1)
        sep.setStyleSheet("background-color: rgba(136, 196, 188, 34); margin: 4px 2px;")
        sbl.addWidget(sep)

        cap2 = QLabel("РАБОЧИЕ РАЗДЕЛЫ", self.sidebar)
        cap2.setObjectName("SectionCap")
        sbl.addWidget(cap2)

        for key, title in (
            ("reminders", "Напоминания · этап 3.2"),
            ("capture", "Окна и запись · этап 3.2"),
            ("settings", "Настройки"),
            ("diagnostics", "Диагностика"),
        ):
            self._nav_buttons[key] = self._add_nav_btn(sbl, key, title)

        sbl.addStretch(1)
        self.btn_classic_ui = QPushButton("Прежний интерфейс", self.sidebar)
        self.btn_classic_ui.setToolTip("Вернуться к проверенному прежнему окну без потери данных")
        self.btn_classic_ui.clicked.connect(self.switch_to_classic_requested)
        self.btn_classic_ui.hide()
        sbl.addWidget(self.btn_classic_ui)
        self.sidebar_footer = QLabel("SkynetVS Desktop 3.1\nЛокальный профиль · без сети", self.sidebar)
        self.sidebar_footer.setObjectName("MutedNote")
        self.sidebar_footer.setWordWrap(True)
        sbl.addWidget(self.sidebar_footer)

        bl.addWidget(self.sidebar)
        bl.addWidget(self.stack, 1)
        root.addWidget(body, 1)

        # Build working Page 0: Команды
        self._build_commands_page()
        # Build honest staged placeholders (never fake-working!) + Settings R40 isolation check
        self._build_staged_page(
            "chat",
            "Спросить Core",
            "Перенос чата в PySide6 запланирован отдельным этапом (3.2). В текущем этапе 3.1 раздел недоступен для исполнения; эталон поведения зафиксирован в skynetvs-stage3.1-desktop.html.",
        )
        self._build_staged_page(
            "learning",
            "Обучение",
            "Перенос страницы обучения в PySide6 запланирован отдельным этапом (3.2). Правила валидации (1–180 мин.) и обязательной повторной проверки зафиксированы в HTML-эталоне 3.1.",
        )
        self._build_staged_page(
            "reminders",
            "Напоминания",
            "Отдельная вкладка очереди напоминаний подключается на следующем этапе. Создание и проверка напоминаний через Host уже работают на странице «Команды».",
        )
        self._build_staged_page(
            "capture",
            "Окна и запись",
            "Перенос управления записью и окнами выполняется отдельным этапом. Индикатор и кнопка остановки активной записи в шапке уже независимы от статуса микрофона.",
        )
        self._build_settings_r40_page()
        self._build_diagnostics_page()

        self.select_page("commands")

        # Wire signals
        self.btn_to_compact.clicked.connect(self.to_compact_requested)
        self.btn_interrupt.clicked.connect(self.interrupt_requested)
        self.btn_voice.clicked.connect(self.toggle_voice_requested)
        self.btn_spoken_mode.clicked.connect(self.spoken_mode_cycle_requested)
        self.btn_stop_rec.clicked.connect(self.stop_recording_requested)
        self.btn_mode.clicked.connect(self.behavior_toggle_requested)
        self.ptt_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
        self.ptt_shortcut.setContext(Qt.WindowShortcut)
        self.ptt_shortcut.activated.connect(self.push_to_talk_requested)

    def _add_nav_btn(self, layout: QVBoxLayout, key: str, title: str) -> QPushButton:
        btn = QPushButton(title, self.sidebar)
        btn.setObjectName("NavBtn")
        btn.clicked.connect(lambda _c=False, k=key: self.select_page(k))
        layout.addWidget(btn)
        return btn

    def _build_commands_page(self) -> None:
        page = QWidget(self.stack)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(14, 10, 14, 10)
        pl.setSpacing(8)
        self._cmd_page_layout = pl

        head_row = QHBoxLayout()
        title = QLabel("Команды", page)
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Локальное выполнение и подтверждение действий",
            page,
        )
        sub.setObjectName("MutedNote")
        sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.journal_count = QLabel("Записей: 0", page)
        self.journal_count.setObjectName("MutedNote")
        head_row.addWidget(title)
        head_row.addWidget(sub, 1)
        head_row.addWidget(self.journal_count)
        pl.addLayout(head_row)

        # Command input panel
        inp_panel = QFrame(page)
        inp_panel.setObjectName("PanelCard")
        il = QHBoxLayout(inp_panel)
        il.setContentsMargins(10, 8, 10, 8)
        il.setSpacing(8)
        self.cmd_input = QLineEdit(inp_panel)
        self.cmd_input.setPlaceholderText("Введите команду текстом…")
        self.btn_ptt = QPushButton("🎤", inp_panel)
        self.btn_ptt.setObjectName("IconBtn")
        self.btn_ptt.setFixedSize(36, 30)
        self.btn_ptt.setAccessibleName("Голосовая команда")
        self.btn_ptt.setToolTip("Разовый голосовой ввод (Ctrl+Space)")
        self.btn_send = QPushButton("Отправить", inp_panel)
        self.btn_send.setObjectName("PrimaryBtn")
        il.addWidget(self.cmd_input, 1)
        il.addWidget(self.btn_ptt)
        il.addWidget(self.btn_send)
        pl.addWidget(inp_panel)

        # Dynamic Active Attention Zone (visible ONLY when waiting/clarify/decision/dictation/suggestion is active)
        self.attention_zone = _AttentionScrollArea(page)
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
        self.clarify_opts_layout = QHBoxLayout(self.clarify_opts_box)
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
        dl.setContentsMargins(10, 8, 10, 9)
        dl.setSpacing(6)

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
        self.target_view.setMinimumHeight(54)
        self.target_view.setMaximumHeight(96)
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
        self.btn_edit_in_input = QPushButton("✎ В строку ввода", self.decision_card)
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
        self.suggestion_bar.setStyleSheet(
            "QFrame {background-color: rgba(240, 179, 71, 22); border: 1px solid rgba(245, 179, 66, 115); border-radius: 8px;}"
        )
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
        self.btn_suggestion_dismiss = QPushButton("✕", self.suggestion_bar)
        self.btn_suggestion_dismiss.setObjectName("IconBtn")
        self.btn_suggestion_dismiss.setFixedSize(24, 22)
        self.btn_suggestion_dismiss.setToolTip("Скрыть подсказку")
        sg_top.addWidget(self.suggestion_label, 1)
        sg_top.addWidget(self.btn_suggestion_dismiss)
        sg_btns = QHBoxLayout()
        sg_btns.setSpacing(6)
        self.btn_suggestion_run = QPushButton("Выполнить вариант", self.suggestion_bar)
        self.btn_suggestion_run.setObjectName("PrimaryBtn")
        self.btn_suggestion_run.setStyleSheet("padding: 4px 10px; font-size: 11.5px;")
        self.btn_suggestion_edit = QPushButton("✎ В строку ввода", self.suggestion_bar)
        self.btn_suggestion_edit.setStyleSheet("padding: 4px 10px; font-size: 11.5px;")
        self.btn_suggestion_teach = QPushButton("Обучить на этой фразе", self.suggestion_bar)
        self.btn_suggestion_teach.setStyleSheet("padding: 4px 10px; font-size: 11.5px;")
        sg_btns.addWidget(self.btn_suggestion_run)
        sg_btns.addWidget(self.btn_suggestion_edit)
        sg_btns.addWidget(self.btn_suggestion_teach)
        sg_btns.addStretch(1)
        sgl.addLayout(sg_top)
        sgl.addLayout(sg_btns)
        self.suggestion_bar.hide()
        al.addWidget(self.suggestion_bar)

        self.attention_zone.hide()
        pl.addWidget(self.attention_zone)

        # Single-column Scrollable UI 2.0 Dialogue Feed
        self.feed_scroll = QScrollArea(page)
        self.feed_scroll.setWidgetResizable(True)
        self.feed_scroll.setFrameShape(QFrame.NoFrame)
        self.feed_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.feed_scroll.setMinimumHeight(80)
        self.command_feed = QWidget(self.feed_scroll)
        self.feed_host = self.command_feed
        self.feed_layout = QVBoxLayout(self.command_feed)
        self.feed_layout.setContentsMargins(0, 0, 4, 0)
        self.feed_layout.setSpacing(8)
        self.feed_scroll.setWidget(self.command_feed)

        # Friendly Welcome Card (shown when journal is empty)
        self.welcome_card = QFrame(self.command_feed)
        self.welcome_card.setObjectName("WelcomeCard")
        wl = QVBoxLayout(self.welcome_card)
        wl.setContentsMargins(14, 12, 14, 12)
        wl.setSpacing(8)
        w_title = QLabel("Добро пожаловать в SkynetVS", self.welcome_card)
        w_title.setStyleSheet("font-size:15px;font-weight:600;color:#eff8f6;")
        w_hint = QLabel(
            "Введите команду выше, нажмите 🎤 для голосового ввода или выберите готовый пример:",
            self.welcome_card,
        )
        w_hint.setObjectName("MutedNote")
        w_hint.setWordWrap(True)
        wl.addWidget(w_title)
        wl.addWidget(w_hint)

        ex_grid = QGridLayout()
        ex_grid.setContentsMargins(0, 2, 0, 0)
        ex_grid.setSpacing(7)
        examples = (
            ("👋 Привет", "привет"),
            ("⏱ Таймер на 5 минут", "поставь таймер на 5 минут"),
            ("🌤 Погода", "какая погода"),
            ("📋 Список напоминаний", "список напоминаний"),
        )
        for idx, (label, cmd) in enumerate(examples):
            chip = QPushButton(label, self.welcome_card)
            chip.setObjectName("ExampleChip")
            chip.clicked.connect(lambda _c=False, c=cmd: self.submit_requested.emit(c, self.card_id))
            ex_grid.addWidget(chip, idx // 2, idx % 2)
            self.example_buttons.append(chip)
        wl.addLayout(ex_grid)
        self.feed_layout.addWidget(self.welcome_card)

        self._cards_layout = QVBoxLayout()
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(8)
        self.feed_layout.addLayout(self._cards_layout)

        # Persistent bars mounted dynamically into the newest FeedCard (never deleted on rebuild)
        self.quick_actions_bar = QFrame(self.command_feed)
        self.quick_actions_bar.setStyleSheet("QFrame {background: transparent; border: none;}")
        self.quick_actions_layout = QHBoxLayout(self.quick_actions_bar)
        self.quick_actions_layout.setContentsMargins(0, 4, 0, 0)
        self.quick_actions_layout.setSpacing(6)
        self.quick_actions_bar.hide()

        self.teach_bar = QFrame(self.command_feed)
        self.teach_bar.setStyleSheet(
            "QFrame {background-color: rgba(38, 184, 160, 26); border: 1px solid rgba(62, 224, 198, 110); border-radius: 8px;}"
        )
        tbl = QHBoxLayout(self.teach_bar)
        tbl.setContentsMargins(10, 6, 10, 6)
        tbl.setSpacing(8)
        self.teach_label = QLabel(
            "Эту фразу можно привязать к личному действию:",
            self.teach_bar,
        )
        self.teach_label.setTextFormat(Qt.PlainText)
        self.teach_label.setWordWrap(True)
        self.teach_label.setStyleSheet("color:#c7f7ee;font-size:11.5px;border:none;background:transparent;")
        self.btn_teach_phrase = QPushButton("Обучить на этой фразе", self.teach_bar)
        self.btn_teach_phrase.setObjectName("PrimaryBtn")
        tbl.addWidget(self.teach_label, 1)
        tbl.addWidget(self.btn_teach_phrase)
        self.teach_bar.hide()

        self._cards_layout.addWidget(self.quick_actions_bar)
        self._cards_layout.addWidget(self.teach_bar)
        self.feed_layout.addStretch(1)
        pl.addWidget(self.feed_scroll, 1)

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
        badge = QLabel("Раздел не подключён в этапе 3.1 (недостоверная имитация отключена)", card)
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
            "Служебные коды операций, состояние VoiceState и отметка лабораторного режима вынесены сюда, "
            "чтобы не перегружать основной экран «Команды». Полная сверка спорных операций переносится в этапе 3.2.",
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

    def select_page(self, key: str) -> None:
        idx = self._page_indices.get(key)
        if idx is None:
            return
        self.stack.setCurrentIndex(idx)
        for k, btn in self._nav_buttons.items():
            btn.setProperty("active", k == key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.page_selected.emit(key)

    def install_production_pages(self, pages: dict[str, QWidget], *, app_version: str, profile_label: str) -> None:
        """Replace staged 3.1 placeholders with real production 3.2 pages."""
        self._production_mode = True
        titles = {
            "commands": "Команды",
            "chat": "Спросить Core",
            "learning": "Обучение",
            "reminders": "Напоминания",
            "capture": "Окна и запись",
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
        self.setWindowTitle(f"{app_version} · {profile_label}")

    def closeEvent(self, event) -> None:
        if callable(self._close_handler):
            self._close_handler(event)
            return
        super().closeEvent(event)

    def set_workarea(self, rect: QRect) -> None:
        self._workarea = QRect(rect)
        pad = 10
        frame_dw = max(0, self.frameGeometry().width() - self.geometry().width())
        frame_dh = max(0, self.frameGeometry().height() - self.geometry().height())
        # Reserve standard Win32 titlebar/border overhead before first show on Windows QPA
        if frame_dh == 0 and not (self.windowFlags() & Qt.FramelessWindowHint):
            frame_dw, frame_dh = 16, 38
        max_client_w = max(620, rect.width() - pad * 2 - frame_dw)
        max_client_h = max(420, rect.height() - pad * 2 - frame_dh)
        w = min(1040, max_client_w)
        h = min(660, max_client_h)
        self.setMinimumSize(min(620, w), min(420, h))
        self.setMaximumSize(max_client_w, max_client_h)
        self.resize(w, h)
        total_w = w + frame_dw
        total_h = h + frame_dh
        x = rect.left() + max(pad, (rect.width() - total_w) // 2)
        y = rect.top() + max(pad, (rect.height() - total_h) // 2)
        self.move(x, y)
        low = rect.height() <= 560
        self.attention_zone.set_max_cap(215 if low else 340)
        self.target_view.setMinimumHeight(44 if low else 54)
        self.target_view.setMaximumHeight(54 if low else 88)
        self._cmd_page_layout.setContentsMargins(12, 6 if low else 10, 12, 6 if low else 10)
        self._cmd_page_layout.setSpacing(5 if low else 8)

    def mount_orb(self, orb_widget: QWidget) -> None:
        if orb_widget.parent() is not self.orb_slot:
            orb_widget.setParent(self.orb_slot)
            self.orb_slot_layout.addWidget(orb_widget, 0, Qt.AlignCenter)
            orb_widget.show()

    def update_mic_level(self, level: float, db_fs: float, *, active: bool) -> None:
        self.mic_meter.set_reading(level, db_fs, active=active)

    def apply_state(self, state: UIState) -> None:
        self.card_id = state.card_id()
        vs = state.voice_state
        self.voice_title.setText(CORE_LABELS[vs.core])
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
        self.mic_pill.setProperty("micTone", mic_tone)
        self.mic_pill.style().unpolish(self.mic_pill)
        self.mic_pill.style().polish(self.mic_pill)
        self.update_mic_level(
            state.mic_level,
            state.mic_db,
            active=vs.mic in (Mic.ADDRESS, Mic.COMMAND, Mic.INTERRUPT),
        )

        self.perm_pill.setText("Голос разрешён" if state.voice_allowed else "Голос выключен")
        self.decision_pill.setVisible(state.has_active_decision())
        self.btn_interrupt.setVisible(vs.core == Core.SPEAKING)
        self.btn_interrupt.setEnabled(vs.core == Core.SPEAKING)
        self.btn_voice.setText("🎙 Голос вкл." if state.voice_allowed else "🔇 Голос выкл.")
        spoken_mode = str(getattr(state, "spoken_mode", "off") or "off")
        if spoken_mode == "always":
            self.btn_spoken_mode.setText("🔊 Всегда")
            self.btn_spoken_mode.setToolTip("Озвучивать все ответы (текст и голос)")
        elif spoken_mode == "voice_only":
            self.btn_spoken_mode.setText("🔉 Только голос")
            self.btn_spoken_mode.setToolTip("Озвучивать только голосовые команды и уведомления")
        else:
            self.btn_spoken_mode.setText("🔇 Тихо")
            self.btn_spoken_mode.setToolTip("Озвучивание выключено")
        self.btn_mode.setText("Режим Б" if state.behavior.value == "B" else "Режим А")

        ptt_active = vs.mic == Mic.COMMAND
        if ptt_active != self._ptt_active:
            self._ptt_active = ptt_active
            self.btn_ptt.setText("⏹" if ptt_active else "🎤")
            self.btn_ptt.setProperty("pttActive", ptt_active)
            self.btn_ptt.setObjectName("PrimaryBtn" if ptt_active else "IconBtn")
            self.btn_ptt.setStyleSheet("padding: 0px; font-size: 13px;" if ptt_active else "")
            self.btn_ptt.setToolTip(
                "Остановить голосовой ввод (Ctrl+Space)"
                if ptt_active
                else "Разовый голосовой ввод (Ctrl+Space)"
            )
            self.btn_ptt.style().unpolish(self.btn_ptt)
            self.btn_ptt.style().polish(self.btn_ptt)

        # Independent Recording simulation indicator
        self.rec_bar.setVisible(state.recording_active)
        if state.recording_active:
            mm, ss = divmod(state.recording_seconds, 60)
            prefix = "● Идёт запись" if state.is_production else "● Имитация записи"
            self.rec_label.setText(f"{prefix} · {mm:02d}:{ss:02d}")
        if self._production_mode and "reminders" in self._nav_buttons:
            n = state.unread_count
            self._nav_buttons["reminders"].setText(f"Напоминания · {n}" if n else "Напоминания")

        # Persistent mic warning banner (R40 635f185b)
        warn = format_voice_warning(vs)
        self.warning_banner.setVisible(bool(warn))
        self.warning_label.setText(warn)

        # Sync command draft & placeholder
        self.cmd_input.setPlaceholderText(format_placeholder(vs, state.voice_allowed))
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
                for label, val in clar.options:
                    btn = QPushButton(label, self.clarify_opts_box)
                    btn.setObjectName("PrimaryBtn")
                    btn.setStyleSheet("padding: 5px 12px;")
                    btn.clicked.connect(lambda _c=False, v=val, uid=clar.nonce: self.clarify_option_requested.emit(v, uid))
                    self.clarify_opts_layout.addWidget(btn)
                self.clarify_opts_layout.addStretch(1)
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
            full_text = (
                dec.target_full
                if dec.target_full.startswith(("Сохранить ", "Отменить ", "Заменить "))
                else f"{dec.action_label}: {dec.target_full}"
            )
            dec_key = (dec.nonce, dec.action_label, dec.target_full)
            if dec_key != self._rendered_decision_key or self.target_view.toPlainText() != full_text:
                self._rendered_decision_key = dec_key
                self.target_view.setPlainText(full_text)
            bar = self.target_view.verticalScrollBar()
            long_target = len(dec.target_full) > 90 or (bar is not None and bar.maximum() > 0)
            self.tail_chip.setVisible(long_target)
            if long_target:
                self.tail_chip.setText(
                    f"Полная длина цели: {len(dec.target_full)} симв. (прокрутите поле выше для сверки) · "
                    f"окончание: «…{dec.target_full[-40:]}»"
                )
            self.params_label.setText(dec.params_text)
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

        # Diagnostics technical details (isolated off main Commands screen; skipped when production DiagnosticsPage replaced placeholder)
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

        # Rebuild Dialogue Feed cards ONLY when journal entries actually change (zero 40ms flicker!)
        self._rebuild_feed_cards(state)

        # Tier 1 inline quick actions (rebuild buttons only when action tuple changes!)
        raw_actions = list(getattr(state, "quick_actions", None) or ())
        qa_key = tuple((str(a.action_id), str(a.label)) for a in raw_actions)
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
                for aid, label in qa_key:
                    btn = QPushButton(label, self.quick_actions_bar)
                    btn.setStyleSheet("padding: 4px 10px; font-size: 11.5px;")
                    btn.clicked.connect(lambda _c=False, a=aid: self.quick_action_requested.emit(a))
                    self.quick_actions_layout.addWidget(btn)
                    self.quick_action_buttons[aid] = btn
                self.quick_actions_layout.addStretch(1)
        self.quick_actions_bar.setVisible(bool(qa_key))

        show_teach = (
            state.teachable_phrase is not None
            and not state.has_active_decision()
            and state.pending_clarification is None
        )
        self.teach_bar.setVisible(show_teach)
        if show_teach and state.teachable_phrase is not None:
            ph_txt = state.teachable_phrase[0]
            self.teach_label.setText(
                f"Фраза «{ph_txt}» не распознана как команда — привяжите её к действию:"
            )
        if self.feed_cards and (show_teach or bool(qa_key)):
            top_card = self.feed_cards[0]
            if top_card.layout() is not None:
                top_card.layout().activate()
            self._cards_layout.activate()
            self.command_feed.adjustSize()

        self.journal_count.setText(f"Записей: {len(state.journal)}")
        journal_txt = "\n\n".join(
            f"[{e.timestamp}] {e.command} — {e.status}\n{e.detail}" for e in state.journal
        )
        if self.journal_view.toPlainText() != journal_txt:
            self.journal_view.setPlainText(journal_txt)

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
            for entry in state.journal:
                card = QFrame(self.command_feed)
                card.setObjectName("FeedCard")
                cl = QVBoxLayout(card)
                cl.setContentsMargins(12, 9, 12, 9)
                cl.setSpacing(5)

                top_row = QHBoxLayout()
                top_row.setContentsMargins(0, 0, 0, 0)
                top_row.setSpacing(8)
                icon = "🎤" if getattr(entry, "source", "text") == "voice" else "⌨"
                cmd_lbl = QLabel(f"{icon}  {entry.command}", card)
                cmd_lbl.setObjectName("FeedCommand")
                cmd_lbl.setTextFormat(Qt.PlainText)
                cmd_lbl.setWordWrap(True)
                cmd_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                cmd_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)

                ts_lbl = QLabel(entry.timestamp, card)
                ts_lbl.setObjectName("MutedNote")
                ts_lbl.setTextFormat(Qt.PlainText)

                tone = entry.tone if entry.tone in ("ok", "warn", "err") else "ok"
                badge = QLabel(entry.status, card)
                badge.setObjectName("FeedBadge")
                badge.setTextFormat(Qt.PlainText)
                badge.setProperty("tone", tone)

                top_row.addWidget(cmd_lbl, 1)
                top_row.addWidget(ts_lbl, 0, Qt.AlignTop)
                top_row.addWidget(badge, 0, Qt.AlignTop)

                detail_lbl = QLabel(entry.detail, card)
                detail_lbl.setObjectName("FeedDetail")
                detail_lbl.setTextFormat(Qt.PlainText)
                detail_lbl.setWordWrap(True)
                detail_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                detail_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)

                cl.addLayout(top_row)
                cl.addWidget(detail_lbl)
                sub_text = str(getattr(entry, "subtitle", "") or "").strip()
                if sub_text:
                    sub_lbl = QLabel(sub_text, card)
                    sub_lbl.setObjectName("FeedMediaSubtitle")
                    sub_lbl.setTextFormat(Qt.PlainText)
                    sub_lbl.setWordWrap(True)
                    sub_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                    sub_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
                    sub_lbl.setStyleSheet("color:#8df5e5;font-size:11.5px;border:none;background:transparent;")
                    cl.addWidget(sub_lbl)
                self._cards_layout.addWidget(card)
                card.show()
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

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.decision_card.isVisible() and self.btn_reject.isEnabled():
            self.reject_requested.emit(self.card_id)
            event.accept()
            return
        super().keyPressEvent(event)
