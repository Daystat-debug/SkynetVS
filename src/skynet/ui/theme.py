"""Cohesive dark-graphite QSS theme for SkynetVS Desktop UI 3.0 (Core Stage)."""

DESKTOP_QSS = """
QWidget,
QLabel,
QPushButton,
QLineEdit,
QPlainTextEdit,
QTextEdit,
QComboBox,
QSpinBox,
QCheckBox,
QListWidget,
QTabBar,
QMenu,
QToolTip {
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
}
QWidget#SkynetExpandedWindow {
    color: #eaf4f2;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
    font-size: 13px;
}
QWidget#StageBody, QStackedWidget#StageStack, QWidget#StagePage {
    background: transparent;
}
QWidget#SkynetCompactCompanion {
    background: transparent;
    border: none;
    color: #eaf4f2;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
    font-size: 13px;
}

QFrame#DeskHeader {
    background-color: #0b131e;
    border-bottom: 1px solid rgba(136, 196, 188, 30);
}
QFrame#DeskHeader[stageMode="true"] {
    background-color: transparent;
    border-bottom: none;
}
QFrame#SectionNavBar {
    background-color: #0b131e;
    border-bottom: 1px solid rgba(136, 196, 188, 28);
}
QFrame#StageDrawer {
    background: transparent;
    border: none;
}
QFrame#DrawerSection {
    background: transparent;
    border: none;
}
QFrame#DrawerDivider {
    background-color: rgba(136, 196, 188, 22);
    border: none;
    min-height: 1px;
    max-height: 1px;
}
QFrame#DrawerTile {
    background-color: rgba(255, 255, 255, 8);
    border: 1px solid rgba(136, 196, 188, 22);
    border-radius: 11px;
}
QFrame#DrawerTile:hover {
    background-color: rgba(38, 184, 160, 22);
    border-color: rgba(88, 226, 204, 72);
}
QPushButton#DrawerPresetBtn {
    background-color: rgba(38, 184, 160, 18);
    color: #d0f2ec;
    border: 1px solid rgba(88, 226, 204, 64);
    border-radius: 13px;
    min-height: 28px;
    padding: 3px 12px;
    font-size: 11.5px;
    font-weight: 500;
}
QPushButton#DrawerPresetBtn:hover:!disabled {
    background-color: rgba(46, 204, 180, 52);
    border-color: #58f0d8;
    color: #ffffff;
}
QPushButton#DrawerPresetBtn:pressed:!disabled {
    background-color: rgba(30, 164, 142, 62);
}
QPushButton#DrawerCloseBtn {
    background-color: rgba(255, 255, 255, 10);
    border: 1px solid rgba(136, 196, 188, 36);
    border-radius: 14px;
    padding: 0px;
}
QPushButton#DrawerCloseBtn:hover:!disabled {
    background-color: rgba(255, 255, 255, 22);
    border-color: rgba(136, 196, 188, 92);
}
QLineEdit#DrawerSearchEdit {
    background-color: rgba(255, 255, 255, 8);
    color: #eef8f6;
    border: 1px solid rgba(136, 196, 188, 42);
    border-radius: 13px;
    padding: 6px 12px;
    font-size: 12px;
}
QLineEdit#DrawerSearchEdit:focus {
    background-color: rgba(15, 28, 42, 224);
    border: 1px solid rgba(82, 232, 206, 142);
}
QWidget#SectionsPopover {
    background: transparent;
    border: none;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
}
QPushButton#SectionTileBtn {
    background-color: rgba(255, 255, 255, 7);
    border: 1px solid rgba(136, 196, 188, 28);
    border-radius: 13px;
    padding: 0px;
}
QPushButton#SectionTileBtn:hover:!disabled {
    background-color: rgba(38, 184, 160, 32);
    border-color: rgba(88, 232, 210, 128);
}
QPushButton#SectionTileBtn:pressed:!disabled {
    background-color: rgba(30, 164, 142, 48);
}
QPushButton#SectionTileBtn[active="true"] {
    background-color: rgba(38, 184, 160, 44);
    border: 1px solid #4ae0ca;
}
QFrame#SectionTileIconBox {
    background-color: rgba(38, 184, 160, 22);
    border: 1px solid rgba(88, 226, 204, 52);
    border-radius: 10px;
}
QFrame#SectionTileIconBox[active="true"] {
    background-color: rgba(46, 204, 180, 56);
    border-color: rgba(98, 240, 218, 132);
}
QFrame#StageInputCapsule {
    background-color: rgba(14, 24, 35, 218);
    border: 1px solid rgba(110, 228, 208, 68);
    border-radius: 22px;
}
QFrame#StageInputCapsule:hover {
    border: 1px solid rgba(110, 228, 208, 108);
}
QFrame#StageInputCapsule[focused="true"] {
    background-color: rgba(16, 28, 41, 232);
    border: 1px solid rgba(82, 232, 206, 145);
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
    color: #eef9f7;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.4px;
}
QLabel#StageSubtitle {
    color: #7fa39e;
    font-size: 12px;
}
QPushButton#StageTimerPill {
    background-color: rgba(20, 48, 56, 168);
    border: 1px solid rgba(74, 224, 202, 118);
    border-radius: 13px;
    min-height: 22px;
    padding: 3px 13px;
    color: #a8fff0;
    font-family: "Cascadia Mono", "Consolas", "Segoe UI", monospace;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#StageTimerPill:hover:!disabled {
    background-color: rgba(46, 198, 174, 54);
    border-color: #58f0d8;
    color: #ffffff;
}
QPushButton#HeaderVoiceBtn {
    background-color: rgba(16, 28, 40, 175);
    color: #9db8b4;
    border: 1px solid rgba(136, 196, 188, 42);
    border-radius: 11px;
    min-height: 20px;
    padding: 4px 12px;
    font-size: 11.5px;
    font-weight: 500;
}
QPushButton#HeaderVoiceBtn:hover:!disabled {
    background-color: rgba(24, 42, 58, 215);
    border-color: rgba(136, 196, 188, 102);
    color: #eaf7f5;
}
QPushButton#HeaderVoiceBtn[voiceActive="true"] {
    background-color: rgba(34, 184, 158, 36);
    border: 1px solid rgba(74, 224, 202, 138);
    color: #a8fff0;
    font-weight: 600;
}
QPushButton#HeaderIconBtn {
    background-color: rgba(16, 28, 40, 175);
    color: #d6ebe7;
    border: 1px solid rgba(136, 196, 188, 42);
    border-radius: 9px;
    padding: 0px;
}
QPushButton#HeaderIconBtn:hover:!disabled {
    background-color: rgba(24, 42, 58, 220);
    border-color: rgba(120, 226, 208, 112);
    color: #ffffff;
}
QPushButton#HeaderIconBtn[active="true"], QPushButton#HeaderIconBtn:checked {
    background-color: rgba(38, 184, 160, 48);
    border: 1px solid rgba(76, 224, 200, 132);
}
QPushButton#HeaderIconBtn[hasBadge="true"] {
    border-color: rgba(245, 184, 76, 135);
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
QPushButton#BackStageBtn {
    background-color: rgba(38, 184, 160, 28);
    color: #9af8e8;
    border: 1px solid rgba(74, 224, 202, 95);
    border-radius: 11px;
    padding: 4px 9px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#BackStageBtn:hover:!disabled {
    background-color: rgba(46, 198, 174, 52);
    border-color: #54ebd3;
    color: #ffffff;
}
QPushButton#StagePttBtn {
    background-color: #22b89e;
    border: 1px solid #3ae2c6;
    border-radius: 17px;
    padding: 0px;
}
QPushButton#StagePttBtn:hover:!disabled {
    background-color: #34cfb4;
    border-color: #62f2da;
}
QPushButton#StagePttBtn[pttActive="true"] {
    background-color: #df5d52;
    border: 1px solid #ff8c80;
}
QPushButton#StagePttBtn[pttActive="true"]:hover:!disabled {
    background-color: #ec7065;
}
QPushButton#CapsuleIconBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 16px;
    padding: 0px;
}
QPushButton#CapsuleIconBtn:hover:!disabled {
    background-color: rgba(255, 255, 255, 14);
    border-color: rgba(136, 196, 188, 44);
}
QPushButton#StageSendBtn {
    background-color: rgba(255, 255, 255, 16);
    border: 1px solid rgba(136, 196, 188, 52);
    border-radius: 17px;
    padding: 0px;
}
QPushButton#StageSendBtn:hover:!disabled {
    background-color: rgba(46, 198, 174, 52);
    border-color: rgba(82, 232, 206, 132);
}
QPushButton#StageSendBtn:disabled {
    background-color: rgba(255, 255, 255, 8);
    border-color: rgba(136, 196, 188, 24);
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
    background-color: rgba(38, 29, 14, 235);
    border: 1px solid rgba(245, 179, 66, 155);
    border-radius: 12px;
}
QFrame#ClarifyCard {
    background-color: rgba(15, 37, 50, 235);
    border: 1px solid rgba(74, 212, 224, 145);
    border-radius: 12px;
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
QFrame#TeachBar {
    background-color: rgba(16, 44, 50, 215);
    border: 1px solid rgba(74, 228, 204, 132);
    border-radius: 10px;
}
QFrame#SuggestionBar {
    background-color: rgba(40, 30, 14, 232);
    border: 1px solid rgba(245, 182, 72, 148);
    border-radius: 10px;
}
QPushButton#TeachPhraseBtn {
    background-color: #16403c;
    color: #edfffc;
    border: 1px solid #4ee8ce;
    border-radius: 8px;
    padding: 5px 11px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#TeachPhraseBtn:hover:!disabled {
    background-color: #1f5953;
    border-color: #7ef7e3;
    color: #ffffff;
}
QPushButton#TeachPhraseBtn:disabled {
    background-color: #0e1d1c;
    color: #5a7875;
    border: 1px solid rgba(78, 232, 206, 36);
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
    color: #96b2ae;
    font-size: 12px;
}
QLabel#SectionCap {
    color: #82a7a2;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.35px;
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
QPushButton#StatusPill {
    background-color: rgba(8, 15, 23, 190);
    border: 1px solid rgba(132, 188, 180, 40);
    border-radius: 11px;
    padding: 4px 10px;
    min-height: 16px;
    color: #82a09c;
    font-size: 11px;
}
QPushButton#StatusPill[decisionTone="true"] {
    background-color: rgba(240, 179, 71, 42);
    border: 1px solid rgba(240, 179, 71, 155);
    color: #ffe0a3;
    font-weight: 600;
}
QPushButton#StatusPill[decisionTone="true"]:hover:!disabled {
    background-color: rgba(240, 179, 71, 74);
    border-color: #ffd070;
    color: #ffffff;
}
QPushButton#StatusPill[decisionTone="true"]:pressed:!disabled {
    background-color: rgba(212, 148, 42, 82);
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
QPushButton:pressed:!disabled {
    background-color: #111e2c;
    border-color: rgba(110, 228, 208, 132);
}
QPushButton:focus {
    border: 1px solid rgba(99, 240, 216, 130);
    outline: none;
}
QPushButton#NavBtn:focus, QPushButton#CapsuleIconBtn:focus, QPushButton#QuickChip:focus {
    border: 1px solid rgba(99, 240, 216, 86);
    outline: none;
}
QPushButton:disabled {
    background-color: #0e1620;
    color: #5d706e;
    border: 1px solid rgba(132, 188, 180, 22);
}
QPushButton#PrimaryBtn {
    background-color: #28c4ab;
    color: #041411;
    border: 1px solid #3ee6ca;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover:!disabled {
    background-color: #3ad4ba;
}
QPushButton#PrimaryBtn:pressed:!disabled {
    background-color: #1c9d87;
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
QPushButton#ApproveBtn:pressed:!disabled {
    background-color: #c78620;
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
QPushButton#DangerBtn:pressed:!disabled {
    background-color: #3a1219;
}
QPushButton#DangerBtn:disabled {
    background-color: #161820;
    color: #636b73;
    border: 1px solid rgba(136, 160, 170, 26);
}
QPushButton#DangerBtn[iconOnly="true"] {
    padding: 0px;
    border-radius: 8px;
}
QPushButton#IconBtn {
    padding: 0px;
    font-size: 13px;
}
QPushButton#NavBtn {
    text-align: center;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 11px;
    color: #9ab3ae;
    padding: 4px 9px;
    font-size: 11.5px;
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
    border: 1px solid rgba(82, 232, 206, 138);
}
QPlainTextEdit#ChatInputEdit {
    background-color: #080f17;
    color: #eaf4f2;
    border: 1px solid rgba(136, 196, 188, 52);
    border-radius: 12px;
    padding: 7px 10px;
    font-size: 12.5px;
}
QPlainTextEdit#ChatInputEdit:focus {
    border: 1px solid rgba(82, 232, 206, 138);
    background-color: #0b1521;
}
QLabel#ChatContourBadge {
    background-color: rgba(38, 184, 160, 20);
    border: 1px solid rgba(88, 226, 204, 68);
    border-radius: 10px;
    padding: 3px 10px;
    color: #9debe0;
    font-size: 11px;
    font-weight: 600;
}
QFrame#ChatUndoBar {
    background-color: rgba(38, 184, 160, 24);
    border: 1px solid rgba(62, 224, 198, 105);
    border-radius: 8px;
}
QPushButton#ChatUndoCloseBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 13px;
    padding: 0px;
}
QPushButton#ChatUndoCloseBtn:hover:!disabled {
    background-color: rgba(255, 255, 255, 16);
    border-color: rgba(136, 196, 188, 72);
}
QFrame#ChatSidebarPanel {
    background-color: #0a121c;
    border: 1px solid rgba(136, 196, 188, 38);
    border-radius: 12px;
}
QLineEdit#ChatSidebarSearch {
    background-color: rgba(16, 28, 42, 185);
    color: #eaf4f2;
    border: 1px solid rgba(136, 196, 188, 44);
    border-radius: 9px;
    padding: 5px 9px;
    font-size: 11.5px;
}
QLineEdit#ChatSidebarSearch:focus {
    border: 1px solid rgba(82, 232, 206, 138);
    background-color: #0e1c2b;
}
QListWidget#ChatSidebarList {
    background-color: transparent;
    border: none;
    outline: 0px;
    padding: 2px 0px;
}
QListWidget#ChatSidebarList::item {
    background: transparent;
    border: none;
    padding: 0px;
}
QPushButton#ChatModelCapsule {
    background-color: rgba(16, 32, 46, 215);
    color: #aef7eb;
    border: 1px solid rgba(82, 224, 202, 86);
    border-radius: 13px;
    padding: 4px 11px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#ChatModelCapsule:hover:!disabled {
    background-color: rgba(34, 178, 156, 48);
    border-color: #54ebd3;
    color: #ffffff;
}
QPushButton#ChatPillToggle, QPushButton#ChatPillBtn {
    background-color: rgba(16, 28, 40, 195);
    color: #b7d2cd;
    border: 1px solid rgba(136, 196, 188, 52);
    border-radius: 13px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 500;
}
QPushButton#ChatPillToggle:hover:!disabled, QPushButton#ChatPillBtn:hover:!disabled {
    background-color: rgba(26, 44, 62, 225);
    border-color: rgba(92, 220, 200, 112);
    color: #eaf7f5;
}
QPushButton#ChatPillToggle:checked {
    background-color: rgba(38, 184, 160, 52);
    border: 1px solid #4ae0ca;
    color: #a8fff0;
    font-weight: 600;
}
QLabel#ChatModelBadge {
    background-color: rgba(38, 184, 160, 22);
    border: 1px solid rgba(82, 224, 202, 66);
    border-radius: 8px;
    padding: 1px 7px;
    color: #8df5e5;
    font-size: 10px;
    font-weight: 600;
}
QLabel#ChatWebSourcesLabel {
    color: #8fd8ce;
    font-size: 11px;
    border: none;
    background: transparent;
    padding-top: 2px;
}
QFrame#MemoryWorkspacePanel {
    background-color: #080e15;
    border: 1px solid rgba(136, 196, 188, 36);
    border-radius: 12px;
}
QFrame#MemoryFactCard {
    background-color: #0c1724;
    border: 1px solid rgba(136, 196, 188, 46);
    border-radius: 10px;
}
QFrame#MemoryFactCard:hover {
    border-color: rgba(82, 224, 202, 108);
    background-color: #102030;
}
QLabel#MemorySourceBadge {
    background-color: rgba(38, 184, 160, 24);
    border: 1px solid rgba(82, 224, 202, 74);
    border-radius: 8px;
    padding: 1px 8px;
    color: #9af8e8;
    font-size: 10.5px;
    font-weight: 600;
}
QLabel#MemorySourceBadge[memSource="voice"] {
    background-color: rgba(74, 224, 202, 28);
    border-color: rgba(74, 224, 202, 102);
    color: #a6fff0;
}
QLabel#MemorySourceBadge[memSource="chat"] {
    background-color: rgba(92, 174, 245, 24);
    border-color: rgba(114, 190, 255, 88);
    color: #b7dcff;
}
QLabel#MemorySourceBadge[memSource="manual"] {
    background-color: rgba(245, 179, 66, 22);
    border-color: rgba(245, 179, 66, 86);
    color: #ffe0a3;
}
QLabel#TunnelStatusPill {
    background-color: rgba(14, 26, 38, 215);
    border: 1px solid rgba(132, 188, 180, 56);
    border-radius: 10px;
    padding: 3px 10px;
    color: #9db8b4;
    font-size: 11.5px;
    font-weight: 600;
}
QLabel#TunnelStatusPill[tunnelTone="active"] {
    background-color: rgba(38, 184, 160, 34);
    border-color: rgba(74, 224, 202, 132);
    color: #9cf8e8;
}
QLabel#TunnelStatusPill[tunnelTone="warn"] {
    background-color: rgba(245, 179, 66, 34);
    border-color: rgba(245, 179, 66, 138);
    color: #ffe0a3;
}
QPlainTextEdit#TargetView {
    background-color: #090e14;
    border: 1px solid rgba(245, 179, 66, 105);
    color: #fff6e3;
    font-weight: 600;
}
QListWidget, QComboBox {
    background-color: #080e15;
    color: #eaf4f2;
    border: 1px solid rgba(136, 196, 188, 62);
    border-radius: 8px;
    padding: 5px 8px;
    font-size: 12px;
}
QSpinBox {
    background-color: #0b1521;
    color: #d8fff8;
    border: 1px solid rgba(98, 214, 198, 72);
    border-radius: 10px;
    padding: 4px 8px;
    min-width: 64px;
    max-width: 82px;
    font-size: 12px;
    font-weight: 600;
}
QSpinBox:focus {
    border: 1px solid rgba(82, 232, 206, 148);
    background-color: #0f1d2d;
}
QSpinBox:disabled {
    background-color: #091018;
    color: #5d706e;
    border-color: rgba(132, 188, 180, 24);
}
QPushButton#StepperBtn {
    background-color: rgba(18, 34, 48, 210);
    color: #cdeee8;
    border: 1px solid rgba(98, 214, 198, 66);
    border-radius: 9px;
    padding: 0px;
}
QPushButton#StepperBtn:hover:!disabled {
    background-color: rgba(38, 184, 160, 44);
    border-color: #54ebd3;
    color: #ffffff;
}
QPushButton#StepperBtn:pressed:!disabled {
    background-color: rgba(28, 152, 132, 58);
}
QComboBox {
    padding: 5px 26px 5px 10px;
}
QComboBox:disabled {
    background-color: #091018;
    color: #5d706e;
    border-color: rgba(132, 188, 180, 24);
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
    background-color: transparent;
    color: #eaf4f2;
    selection-background-color: rgba(46, 198, 174, 60);
    border: none;
    outline: 0px;
    padding: 2px 4px;
}
QComboBox QAbstractItemView::item {
    padding: 4px 8px;
    border-radius: 6px;
}
QCheckBox {
    color: #dcebe8;
    spacing: 8px;
    background: transparent;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
}
QCheckBox::indicator:unchecked {
    background-color: #0b141e;
    border: 1.5px solid #3e6e73;
}
QCheckBox::indicator:unchecked:hover {
    background-color: #10202e;
    border-color: #5eead4;
}
QCheckBox::indicator:checked {
    background-color: #22b89e;
    border: 1.5px solid #52ead0;
}
QCheckBox::indicator:checked:hover {
    background-color: #34cfb4;
    border-color: #7cf5e0;
}
QCheckBox::indicator:disabled {
    background-color: #091018;
    border: 1.5px solid #243a3d;
}
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px 0px 2px 0px;
    border: none;
}
QScrollBar::handle:vertical {
    background-color: rgba(110, 231, 183, 68);
    min-height: 24px;
    border-radius: 3px;
}
QScrollBar::handle:vertical:hover {
    background-color: rgba(110, 231, 183, 130);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    background: none;
    border: none;
    height: 0px;
    width: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 0px 2px 0px 2px;
    border: none;
}
QScrollBar::handle:horizontal {
    background-color: rgba(110, 231, 183, 68);
    min-width: 24px;
    border-radius: 3px;
}
QScrollBar::handle:horizontal:hover {
    background-color: rgba(110, 231, 183, 130);
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    background: none;
    border: none;
    width: 0px;
    height: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
}
QAbstractScrollArea::corner {
    background: transparent;
    border: none;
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

/* UI 3.0 Core Stage Spotlight, Welcome Card, Chips, Timer Hero, Chat Bubbles & Context Menu */
QFrame#FeedCard {
    background: transparent;
    border: none;
}
QFrame#WelcomeCard {
    background-color: rgba(14, 25, 36, 120);
    border: 1px solid rgba(74, 224, 202, 48);
    border-radius: 16px;
}
QLabel#FeedCommand {
    color: #7fa3b0;
    font-size: 12.5px;
    font-weight: 500;
}
QLabel#FeedDetail {
    color: #f0faf8;
    font-size: 16px;
    font-weight: 600;
}
QLabel#FeedMediaSubtitle {
    background-color: rgba(24, 54, 62, 150);
    border: 1px solid rgba(94, 232, 208, 72);
    border-radius: 11px;
    padding: 3px 12px;
    color: #a6f2e4;
    font-size: 12px;
    font-weight: 500;
}
QLabel#FeedBadge {
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 10.5px;
    font-weight: 500;
}
QLabel#FeedBadge[tone="ok"] {
    background-color: rgba(74, 224, 202, 16);
    border: 1px solid rgba(74, 224, 202, 46);
    color: #75ada4;
}
QLabel#FeedBadge[tone="warn"] {
    background-color: rgba(245, 179, 66, 36);
    border: 1px solid rgba(245, 179, 66, 135);
    color: #ffe19e;
    font-weight: 600;
}
QLabel#FeedBadge[tone="err"] {
    background-color: rgba(239, 99, 99, 42);
    border: 1px solid rgba(239, 99, 99, 150);
    color: #ffc0c5;
    font-weight: 600;
}
QPushButton#StageQuickActionBtn {
    background-color: rgba(16, 30, 44, 175);
    color: #cde7e2;
    border: 1px solid rgba(136, 196, 188, 62);
    border-radius: 13px;
    padding: 4px 12px;
    font-size: 11.5px;
}
QPushButton#StageQuickActionBtn:hover:!disabled {
    background-color: rgba(38, 184, 160, 44);
    border-color: rgba(74, 224, 202, 132);
    color: #ffffff;
}
QPushButton#ExampleChip {
    background-color: rgba(18, 34, 48, 175);
    color: #cdeae5;
    border: 1px solid rgba(74, 224, 202, 68);
    border-radius: 14px;
    padding: 6px 14px;
    font-size: 12px;
    text-align: center;
}
QPushButton#ExampleChip:hover:!disabled {
    background-color: rgba(46, 198, 174, 46);
    border-color: #4ae0ca;
    color: #ffffff;
}
QPushButton#QuickChip {
    background-color: #13202f;
    color: #b5d1cc;
    border: 1px solid rgba(136, 196, 188, 56);
    border-radius: 13px;
    padding: 4px 13px;
    font-size: 11.5px;
    font-weight: 600;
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
    font-family: "Cascadia Mono", "Consolas", "Segoe UI", monospace;
    font-size: 28px;
    font-weight: 700;
    color: #9af8e8;
    letter-spacing: 1px;
}
QFrame#ChatBubbleUser {
    background-color: rgba(34, 184, 158, 22);
    border: 1px solid rgba(74, 224, 202, 46);
    border-radius: 10px;
}
QFrame#ChatBubbleCore {
    background-color: #101a27;
    border: 1px solid rgba(136, 196, 188, 34);
    border-radius: 10px;
}
QMenu {
    background-color: rgba(12, 22, 34, 248);
    color: #eaf4f2;
    border: 1px solid rgba(110, 224, 206, 118);
    border-radius: 10px;
    padding: 6px 5px;
    font-size: 12px;
}
QMenu::item {
    background-color: transparent;
    color: #eaf4f2;
    padding: 6px 26px 6px 12px;
    margin: 1px 2px;
    border-radius: 6px;
}
QMenu::item:selected {
    background-color: rgba(46, 204, 180, 78);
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
QMenu::icon {
    padding-left: 4px;
}
QToolTip {
    background-color: #0e1926;
    color: #eef9f7;
    border: 1px solid rgba(92, 220, 200, 115);
    border-radius: 7px;
    padding: 5px 9px;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
    font-size: 11.5px;
}
QSlider {
    background: transparent;
    border: none;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: none;
    width: 0px;
    height: 0px;
}
QFrame#SettingsSaveBar {
    background-color: rgba(10, 18, 28, 240);
    border-top: 1px solid rgba(92, 220, 200, 62);
}
QFrame#SkynetToastFrame {
    background-color: rgba(11, 21, 33, 248);
    border: 1px solid rgba(92, 220, 200, 122);
    border-radius: 12px;
}

/* Desktop 0.9.26–0.9.28: Core Stage 2x2 Telemetry HUD Cards, Compact Pill, Help Drawer */
QWidget#StageHudWing {
    background: transparent;
    border: none;
}
QFrame#StageHudCard {
    background-color: rgba(10, 19, 29, 178);
    border: 1px solid rgba(86, 214, 198, 56);
    border-radius: 11px;
}
QLabel#StageHudCap {
    color: #84aba6;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
    font-size: 8.5px;
    font-weight: 700;
    letter-spacing: 0.15px;
}
QLabel#StageHudAiTag {
    color: #7ee3d2;
    background-color: rgba(34, 168, 148, 22);
    border: 1px solid rgba(74, 224, 202, 58);
    border-radius: 5px;
    padding: 0px 3px;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
    font-size: 8px;
    font-weight: 600;
}
QLabel#StageHudTemp {
    color: #9ed2ca;
    font-family: "Segoe UI", "Segoe UI Variable Display", Arial, sans-serif;
    font-size: 9.5px;
    font-weight: 700;
}
QLabel#StageHudTemp[tempTone="hot"] {
    color: #ff9c8a;
}
QLabel#StageHudValue {
    color: #f0faf8;
    font-family: "Segoe UI", "Segoe UI Variable Display", Arial, sans-serif;
    font-size: 14.5px;
    font-weight: 700;
}
QLabel#StageHudSub {
    color: #89aba6;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
    font-size: 9px;
}
QLabel#StageHudBadge {
    border-radius: 5px;
    padding: 0px 4px;
    font-family: "Segoe UI", "Segoe UI Variable Text", Arial, sans-serif;
    font-size: 8.5px;
    font-weight: 700;
}
QLabel#StageHudBadge[gpuTone="parked"] {
    background-color: rgba(46, 198, 174, 26);
    border: 1px solid rgba(74, 224, 202, 88);
    color: #8ef5e4;
}
QLabel#StageHudBadge[gpuTone="gaming"] {
    background-color: rgba(245, 179, 66, 32);
    border: 1px solid rgba(245, 179, 66, 120);
    color: #ffe0a3;
}
QLabel#StageHudBadge[gpuTone="warm"] {
    background-color: rgba(56, 189, 248, 32);
    border: 1px solid rgba(96, 206, 255, 125);
    color: #9ce0ff;
}
QLabel#StageHudBadge[gpuTone="cpu"] {
    background-color: rgba(148, 186, 196, 28);
    border: 1px solid rgba(148, 186, 196, 86);
    color: #c7dde4;
}
QProgressBar#StageHudBar {
    background-color: rgba(255, 255, 255, 16);
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
}
QProgressBar#StageHudBar::chunk {
    background-color: #36d8be;
    border-radius: 2px;
}
QProgressBar#StageHudBar[barTone="ram"]::chunk {
    background-color: #42c9c4;
}
QProgressBar#StageHudBar[barTone="gpu"]::chunk {
    background-color: #54c6f8;
}
QProgressBar#StageHudBar[barTone="vram"]::chunk {
    background-color: #6ab5ff;
}
QLabel#StageHudCompactPill {
    background-color: rgba(12, 22, 34, 176);
    border: 1px solid rgba(92, 214, 198, 52);
    border-radius: 11px;
    padding: 2px 12px;
    color: #b4d8d2;
    font-family: "Cascadia Mono", "Consolas", "Segoe UI", monospace;
    font-size: 10.5px;
}
QLabel#StageSubtitle[subTone="cmd_window"] {
    color: #7fd4ff;
    font-weight: 600;
}
QLabel#StageSubtitle[subTone="dictation"] {
    color: #8bf5e2;
    font-weight: 600;
}
QPushButton#HelpChipBtn {
    background-color: rgba(22, 42, 54, 150);
    color: #9fe8dc;
    border: 1px solid rgba(92, 220, 200, 62);
    border-radius: 12px;
    padding: 4px 12px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton#HelpChipBtn:hover:!disabled {
    background-color: rgba(38, 184, 160, 48);
    border-color: #54ebd3;
    color: #ffffff;
}
QPushButton#HelpExampleBtn {
    text-align: left;
    background-color: rgba(255, 255, 255, 8);
    color: #e8f6f3;
    border: 1px solid rgba(136, 196, 188, 22);
    border-radius: 11px;
    padding: 7px 11px;
    font-size: 11.5px;
}
QPushButton#HelpExampleBtn:hover:!disabled {
    background-color: rgba(38, 184, 160, 34);
    border-color: rgba(88, 232, 210, 118);
    color: #ffffff;
}
QPushButton#SegmentPill {
    background-color: rgba(14, 25, 37, 190);
    color: #9cb8b3;
    border: 1px solid rgba(136, 196, 188, 44);
    border-radius: 12px;
    padding: 4px 11px;
    font-size: 11.5px;
    font-weight: 500;
}
QPushButton#SegmentPill:hover:!disabled {
    background-color: rgba(24, 42, 58, 225);
    border-color: rgba(92, 220, 200, 108);
    color: #eaf7f5;
}
QPushButton#SegmentPill:checked, QPushButton#SegmentPill[active="true"] {
    background-color: rgba(38, 184, 160, 52);
    border: 1px solid #4ae0ca;
    color: #a8fff0;
    font-weight: 600;
}
QWidget#MemoryEditBox {
    background: transparent;
    border: none;
}
QPushButton#PopoverMemoryBarBtn {
    background-color: rgba(22, 54, 52, 185);
    color: #c2fcf0;
    border: 1px solid rgba(92, 232, 210, 96);
    border-radius: 11px;
    padding: 7px 12px;
    font-size: 12px;
    font-weight: 600;
    text-align: left;
}
QPushButton#PopoverMemoryBarBtn:hover:!disabled {
    background-color: rgba(34, 84, 79, 225);
    border-color: #6cf5df;
    color: #ffffff;
}
QFrame#SpeakerPassportPanel {
    background-color: rgba(8, 16, 26, 175);
    border: 1px solid rgba(94, 218, 200, 58);
    border-radius: 12px;
}
QFrame#SpeakerPassportPanel[locked="true"] {
    background-color: rgba(9, 15, 23, 155);
    border: 1px solid rgba(124, 154, 150, 32);
    border-radius: 12px;
}
QFrame#SpeakerProfileRow {
    background-color: rgba(16, 29, 43, 195);
    border: 1px solid rgba(132, 194, 186, 44);
    border-radius: 9px;
}
QFrame#SpeakerEnrollWizard {
    background-color: rgba(13, 30, 38, 215);
    border: 1px solid rgba(76, 228, 204, 92);
    border-radius: 10px;
}
"""


_DARK_MENU_QSS = (
    DESKTOP_QSS
    + "\nQMenu { background-color: transparent; border: none; border-radius: 10px; padding: 6px 5px; }"
    + "\nQMenu::right-arrow { image: none; width: 0px; height: 0px; }\n"
)


def _make_dark_menu_backdrop_filter(parent):
    from PySide6.QtCore import QEvent, QObject, QRectF
    from PySide6.QtGui import QColor, QPainter, QPen
    from PySide6.QtWidgets import QWidget

    class _DarkMenuBackdropFilter(QObject):
        """Paints an opaque rounded dark-glass card behind QMenu items before QMenu::paintEvent."""

        CORNER_RADIUS = 10.0

        def eventFilter(self, watched, event) -> bool:
            if event.type() == QEvent.Paint and isinstance(watched, QWidget):
                rect = QRectF(watched.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
                if rect.width() > 2.0 and rect.height() > 2.0:
                    with QPainter(watched) as p:
                        p.setRenderHint(QPainter.Antialiasing, True)
                        p.setBrush(QColor(11, 20, 31, 253))
                        p.setPen(QPen(QColor(110, 224, 206, 128), 1.0))
                        p.drawRoundedRect(rect, self.CORNER_RADIUS, self.CORNER_RADIUS)
            return False

    return _DarkMenuBackdropFilter(parent)


def style_dark_menu(menu):
    """Apply frameless translucent dark-glass styling with opaque QPainter rounded backdrop to QMenu."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMenu

    targets = [menu, *menu.findChildren(QMenu)]
    for m in targets:
        m.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        m.setAttribute(Qt.WA_TranslucentBackground, True)
        m.setStyleSheet(_DARK_MENU_QSS)
        if getattr(m, "_dark_menu_backdrop_filter", None) is None:
            flt = _make_dark_menu_backdrop_filter(m)
            m._dark_menu_backdrop_filter = flt
            m.installEventFilter(flt)
    return menu


def build_ru_text_context_menu(edit):
    """Build a dark-styled Russian context menu for QLineEdit / QPlainTextEdit."""
    from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QPlainTextEdit

    menu = QMenu(edit)
    ro = bool(edit.isReadOnly())
    if isinstance(edit, QLineEdit):
        has_sel = bool(edit.hasSelectedText())
        has_txt = bool(edit.text())
        can_undo = bool(edit.isUndoAvailable())
        can_redo = bool(edit.isRedoAvailable())
    elif isinstance(edit, QPlainTextEdit):
        has_sel = bool(edit.textCursor().hasSelection())
        has_txt = bool(edit.toPlainText())
        doc = edit.document()
        can_undo = bool(doc.isUndoAvailable()) if doc is not None else False
        can_redo = bool(doc.isRedoAvailable()) if doc is not None else False
    else:
        has_sel = False
        has_txt = False
        can_undo = False
        can_redo = False

    if ro:
        act_copy = menu.addAction("Копировать")
        act_copy.setEnabled(has_sel)
        act_copy.triggered.connect(edit.copy)
        act_all = menu.addAction("Выделить всё")
        act_all.setEnabled(has_txt)
        act_all.triggered.connect(edit.selectAll)
        return style_dark_menu(menu)

    act_undo = menu.addAction("Отменить")
    act_undo.setEnabled(can_undo)
    act_undo.triggered.connect(edit.undo)

    act_redo = menu.addAction("Повторить")
    act_redo.setEnabled(can_redo)
    act_redo.triggered.connect(edit.redo)

    menu.addSeparator()

    act_cut = menu.addAction("Вырезать")
    act_cut.setEnabled(has_sel)
    act_cut.triggered.connect(edit.cut)

    act_copy = menu.addAction("Копировать")
    act_copy.setEnabled(has_sel)
    act_copy.triggered.connect(edit.copy)

    cb = QApplication.clipboard()
    has_clip = bool(cb is not None and cb.text())
    act_paste = menu.addAction("Вставить")
    act_paste.setEnabled(has_clip)
    act_paste.triggered.connect(edit.paste)

    menu.addSeparator()

    act_all = menu.addAction("Выделить всё")
    act_all.setEnabled(has_txt)
    act_all.triggered.connect(edit.selectAll)

    act_clear = menu.addAction("Очистить")
    act_clear.setEnabled(has_txt)

    def _clear_edit() -> None:
        if isinstance(edit, QLineEdit):
            if edit.text():
                edit.selectAll()
                edit.backspace()
        else:
            edit.clear()

    act_clear.triggered.connect(_clear_edit)
    return style_dark_menu(menu)


def install_ru_context_menu(edit) -> None:
    """Attach the dark Russian context menu to a single QLineEdit or QPlainTextEdit (idempotent)."""
    from PySide6.QtCore import Qt

    if edit is None or bool(edit.property("_sv_ru_ctx_installed")):
        return
    edit.setProperty("_sv_ru_ctx_installed", True)
    edit.setContextMenuPolicy(Qt.CustomContextMenu)

    def _on_ctx(pos, target=edit) -> None:
        menu = build_ru_text_context_menu(target)
        try:
            menu.exec(target.mapToGlobal(pos))
        finally:
            menu.deleteLater()

    edit.customContextMenuRequested.connect(_on_ctx)


def install_ru_context_menu_tree(root) -> None:
    """Attach the dark Russian context menu to every QLineEdit and QPlainTextEdit under root."""
    from PySide6.QtWidgets import QLineEdit, QPlainTextEdit

    if root is None:
        return
    if isinstance(root, (QLineEdit, QPlainTextEdit)):
        install_ru_context_menu(root)
    for cls in (QLineEdit, QPlainTextEdit):
        for w in root.findChildren(cls):
            install_ru_context_menu(w)


def apply_pointing_hand_cursors(root) -> None:
    """Set Qt.PointingHandCursor on all interactive buttons, checkboxes, combos, sliders, and tab bars under root."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QSlider, QTabBar

    if root is None:
        return
    for cls in (QAbstractButton, QComboBox, QSlider, QTabBar):
        for w in root.findChildren(cls):
            w.setCursor(Qt.PointingHandCursor)

