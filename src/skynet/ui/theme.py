"""Cohesive dark-graphite QSS theme for SkynetVS Desktop UI 3.0 (Core Stage)."""

DESKTOP_QSS = """
QWidget#SkynetExpandedWindow {
    background-color: #091019;
    color: #eaf4f2;
    font-family: "Segoe UI Variable", "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}
QWidget#SkynetCompactCompanion {
    background: transparent;
    border: none;
    color: #eaf4f2;
    font-family: "Segoe UI Variable", "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

QFrame#DeskHeader {
    background-color: #0d1622;
    border-bottom: 1px solid rgba(136, 196, 188, 30);
}
QFrame#SectionNavBar {
    background-color: #0b131e;
    border-bottom: 1px solid rgba(136, 196, 188, 28);
}
QFrame#StageDrawer {
    background-color: #0c1520;
    border-left: 1px solid rgba(92, 220, 200, 74);
}
QFrame#StageInputCapsule {
    background-color: #0f1a28;
    border: 1px solid rgba(92, 220, 200, 78);
    border-radius: 18px;
}
QFrame#StageInputCapsule:hover {
    border: 1px solid rgba(102, 236, 214, 128);
}
QLineEdit#StageCmdInput {
    background-color: transparent;
    border: none;
    color: #eff8f6;
    font-size: 13px;
    padding: 4px 6px;
}
QLineEdit#StageCmdInput:focus {
    border: none;
}
QLabel#BrandMark {
    color: #7eeedd;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 2px;
}
QLabel#StageSubtitle {
    color: #8faea9;
    font-size: 12.5px;
}
QPushButton#StageTimerPill {
    background-color: rgba(38, 184, 160, 32);
    border: 1px solid rgba(74, 224, 202, 130);
    border-radius: 13px;
    min-height: 22px;
    padding: 3px 14px;
    color: #a8fff0;
    font-family: "Cascadia Mono", "Consolas", "Segoe UI Variable", monospace;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#StageTimerPill:hover:!disabled {
    background-color: rgba(46, 198, 174, 54);
    border-color: #58f0d8;
    color: #ffffff;
}
QPushButton#HeaderBtn {
    background-color: rgba(22, 36, 52, 190);
    color: #d6ebe7;
    border: 1px solid rgba(136, 196, 188, 44);
    border-radius: 9px;
    padding: 5px 10px;
    font-size: 11.5px;
}
QPushButton#HeaderBtn:hover:!disabled {
    background-color: #1c2f44;
    border-color: rgba(136, 196, 188, 108);
    color: #ffffff;
}
QPushButton#HeaderBtn[active="true"], QPushButton#HeaderBtn:checked {
    background-color: rgba(38, 184, 160, 48);
    border: 1px solid rgba(76, 224, 200, 125);
    color: #a6fff0;
    font-weight: 600;
}
QPushButton#HeaderBtn[hasBadge="true"] {
    border-color: rgba(245, 179, 66, 135);
    color: #ffe3a8;
}
QPushButton#BackStageBtn {
    background-color: rgba(38, 184, 160, 28);
    color: #9af8e8;
    border: 1px solid rgba(74, 224, 202, 95);
    border-radius: 9px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#BackStageBtn:hover:!disabled {
    background-color: rgba(46, 198, 174, 52);
    border-color: #54ebd3;
    color: #ffffff;
}
QPushButton#StageSendBtn {
    background-color: #26b8a0;
    color: #041614;
    border: 1px solid #3ae0c5;
    border-radius: 13px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#StageSendBtn:hover:!disabled {
    background-color: #3ad4ba;
}
QPushButton#StageSendBtn:disabled {
    background-color: #132524;
    color: #5a7875;
    border: 1px solid rgba(56, 214, 188, 30);
}
QFrame#DeskSidebar {
    background-color: #090f17;
    border-right: 1px solid rgba(136, 196, 188, 34);
}
QFrame#PanelCard {
    background-color: #111b27;
    border: 1px solid rgba(136, 196, 188, 36);
    border-radius: 10px;
}
QFrame#DecisionCard {
    background-color: #261d0e;
    border: 1px solid rgba(245, 179, 66, 155);
    border-radius: 10px;
}
QFrame#ClarifyCard {
    background-color: #0f2532;
    border: 1px solid rgba(74, 212, 224, 145);
    border-radius: 10px;
}
QFrame#BlockedNotice {
    background-color: #461b12;
    border: 1px solid rgba(248, 168, 56, 185);
    border-radius: 8px;
}
QFrame#WarningBanner {
    background-color: #4b1813;
    border: 1px solid rgba(248, 168, 56, 190);
    border-radius: 8px;
}
QFrame#RecBar {
    background-color: #5b1420;
    border: 1px solid rgba(239, 99, 99, 180);
    border-radius: 12px;
}

QLabel {
    color: #eaf4f2;
    background: transparent;
}
QLabel#PageTitle {
    font-size: 17px;
    font-weight: 600;
    color: #eff8f6;
}
QLabel#MutedNote {
    color: #96b0ac;
    font-size: 12px;
}
QLabel#SectionCap {
    color: #7ea09c;
    font-size: 11px;
    font-weight: 600;
}
QLabel#WarningText {
    color: #ffe8bc;
    font-weight: 600;
    font-size: 12px;
}
QLabel#TailChip {
    color: #ffe3a8;
    background-color: rgba(245, 179, 66, 36);
    border: 1px solid rgba(245, 179, 66, 95);
    border-radius: 6px;
    padding: 3px 7px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#StatusPill {
    background-color: rgba(8, 15, 23, 190);
    border: 1px solid rgba(132, 188, 180, 40);
    border-radius: 10px;
    padding: 2px 8px;
    color: #82a09c;
    font-size: 11px;
}
QLabel#StatusPill[micTone="unknown"] {
    background-color: #5c1b15;
    border: 1px solid #f8a838;
    color: #ffe6b3;
    font-weight: 600;
}
QLabel#StatusPill[micTone="error"] {
    background-color: #4f1519;
    border: 1px solid #ef6363;
    color: #ffb8b8;
}
QLabel#StatusPill[micTone="active"] {
    border: 1px solid #4ae0ca;
    color: #9bf6e8;
}

QPushButton {
    background-color: #162434;
    color: #eaf4f2;
    border: 1px solid rgba(136, 196, 188, 52);
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 12px;
}
QPushButton:hover:!disabled {
    background-color: #1f3348;
    border-color: rgba(136, 196, 188, 108);
}
QPushButton:focus {
    border: 2px solid #63f0d8;
}
QPushButton:disabled {
    background-color: #0e1620;
    color: #5d706e;
    border: 1px solid rgba(132, 188, 180, 22);
}
QPushButton#PrimaryBtn {
    background-color: #26b8a0;
    color: #041614;
    border: 1px solid #3ae0c5;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover:!disabled {
    background-color: #3ad4ba;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #132524;
    color: #5a7875;
    border: 1px solid rgba(56, 214, 188, 30);
}
QPushButton#ApproveBtn {
    background-color: #e09c2b;
    color: #181003;
    border: 1px solid #f5b94c;
    font-weight: 600;
}
QPushButton#ApproveBtn:hover:!disabled {
    background-color: #f0ae3c;
}
QPushButton#ApproveBtn:disabled {
    background-color: #241d11;
    color: #706046;
    border: 1px solid rgba(245, 179, 66, 38);
}
QPushButton#DangerBtn {
    background-color: #4d1922;
    color: #ffc5cc;
    border: 1px solid rgba(239, 99, 99, 145);
    font-weight: 600;
}
QPushButton#DangerBtn:hover:!disabled {
    background-color: #69212d;
}
QPushButton#IconBtn {
    padding: 0px;
    font-size: 13px;
}
QPushButton#NavBtn {
    text-align: center;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    color: #9ab3ae;
    padding: 5px 10px;
    font-size: 12px;
}
QPushButton#NavBtn:hover:!disabled {
    background-color: rgba(255, 255, 255, 12);
    color: #eaf4f2;
}
QPushButton#NavBtn[active="true"] {
    background-color: rgba(46, 198, 174, 40);
    border: 1px solid rgba(76, 224, 200, 95);
    color: #9af8e8;
    font-weight: 600;
}

QLineEdit, QPlainTextEdit, QTextEdit {
    background-color: #080e15;
    color: #eaf4f2;
    border: 1px solid rgba(136, 196, 188, 62);
    border-radius: 8px;
    padding: 6px 9px;
    font-size: 12px;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 2px solid #52e8ce;
}
QPlainTextEdit#TargetView {
    background-color: #090e14;
    border: 1px solid rgba(245, 179, 66, 105);
    color: #fff6e3;
    font-weight: 600;
}
QListWidget, QComboBox, QSpinBox {
    background-color: #080e15;
    color: #eaf4f2;
    border: 1px solid rgba(136, 196, 188, 62);
    border-radius: 8px;
    padding: 5px 8px;
    font-size: 12px;
}
QListWidget::item {
    padding: 6px 8px;
    border-radius: 6px;
}
QListWidget::item:selected {
    background-color: rgba(46, 198, 174, 52);
    color: #ffffff;
}
QComboBox QAbstractItemView {
    background-color: #0c1520;
    color: #eaf4f2;
    selection-background-color: rgba(46, 198, 174, 60);
    border: 1px solid rgba(136, 196, 188, 72);
}
QCheckBox {
    color: #dcebe8;
    spacing: 7px;
    background: transparent;
}
QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: transparent;
}
QTabWidget::pane {
    background-color: #0b131d;
    border: 1px solid rgba(136, 196, 188, 48);
    border-radius: 8px;
}
QTabBar::tab {
    background-color: #0f1926;
    color: #9ab3ae;
    padding: 5px 10px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabBar::tab:selected {
    background-color: #152636;
    color: #9af8e8;
}

/* UI 2.0 Dialogue Feed, Welcome Card, Chips, Timer Hero, Chat Bubbles & Context Menu */
QFrame#FeedCard {
    background-color: #111b28;
    border: 1px solid rgba(136, 196, 188, 44);
    border-radius: 10px;
}
QFrame#FeedCard:hover {
    background-color: #152233;
    border: 1px solid rgba(136, 196, 188, 92);
}
QFrame#WelcomeCard {
    background-color: #101b29;
    border: 1px solid rgba(74, 224, 202, 72);
    border-radius: 12px;
}
QLabel#FeedCommand {
    color: #f0f9f7;
    font-size: 13px;
    font-weight: 600;
}
QLabel#FeedDetail {
    color: #cfe3df;
    font-size: 12.5px;
}
QLabel#FeedBadge {
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#FeedBadge[tone="ok"] {
    background-color: rgba(38, 184, 160, 38);
    border: 1px solid rgba(74, 224, 202, 120);
    color: #9af8e8;
}
QLabel#FeedBadge[tone="warn"] {
    background-color: rgba(245, 179, 66, 36);
    border: 1px solid rgba(245, 179, 66, 130);
    color: #ffe19e;
}
QLabel#FeedBadge[tone="err"] {
    background-color: rgba(239, 99, 99, 40);
    border: 1px solid rgba(239, 99, 99, 145);
    color: #ffc0c5;
}
QPushButton#ExampleChip {
    background-color: #142434;
    color: #c9ece6;
    border: 1px solid rgba(74, 224, 202, 78);
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    text-align: left;
}
QPushButton#ExampleChip:hover:!disabled {
    background-color: rgba(46, 198, 174, 48);
    border-color: #4ae0ca;
    color: #ffffff;
}
QPushButton#QuickChip {
    background-color: #13202f;
    color: #b5d1cc;
    border: 1px solid rgba(136, 196, 188, 56);
    border-radius: 13px;
    padding: 4px 10px;
    font-size: 11.5px;
}
QPushButton#QuickChip:hover:!disabled {
    background-color: #1c3044;
    border-color: rgba(74, 224, 202, 115);
    color: #eaf4f2;
}
QPushButton#QuickChip:checked, QPushButton#QuickChip[checked="true"] {
    background-color: rgba(38, 184, 160, 56);
    border: 1px solid #4ae0ca;
    color: #a8fff0;
    font-weight: 600;
}
QLabel#TimerHero {
    font-family: "Cascadia Mono", "Consolas", "Segoe UI Variable", monospace;
    font-size: 28px;
    font-weight: 700;
    color: #9af8e8;
    letter-spacing: 1px;
}
QFrame#ChatBubbleUser {
    background-color: rgba(38, 184, 160, 26);
    border: 1px solid rgba(74, 224, 202, 82);
    border-radius: 10px;
}
QFrame#ChatBubbleCore {
    background-color: #111c2a;
    border: 1px solid rgba(136, 196, 188, 52);
    border-radius: 10px;
}
QMenu {
    background-color: #0e1824;
    color: #eaf4f2;
    border: 1px solid rgba(126, 194, 186, 95);
    border-radius: 10px;
    padding: 5px 4px;
    font-size: 12px;
}
QMenu::item {
    background-color: transparent;
    color: #eaf4f2;
    padding: 6px 24px 6px 14px;
    border-radius: 6px;
}
QMenu::item:selected {
    background-color: rgba(46, 198, 174, 52);
    color: #ffffff;
}
QMenu::item:disabled {
    color: #5d706e;
}
QMenu::separator {
    height: 1px;
    background-color: rgba(136, 196, 188, 42);
    margin: 4px 10px;
}
QMenu::indicator {
    width: 14px;
    height: 14px;
    margin-left: 4px;
}
"""
