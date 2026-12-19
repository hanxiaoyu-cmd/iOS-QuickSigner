"""半透明毛玻璃（Glassmorphism）+ Windows 11 Acrylic 现代苹果风 QSS 主题。"""

from core.paths import get_resource_path

_ASSETS_DIR = get_resource_path("ui", "assets")
_CHECK_SVG = (_ASSETS_DIR / "check.svg").as_posix()
_CHEVRON_SVG = (_ASSETS_DIR / "chevron_down.svg").as_posix()

APP_STYLE = """
QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI Variable", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 13px;
    color: #0F172A;
}

QMainWindow, #RootWidget {
    background: transparent;
}

/* 顶部无边框窗口控制按钮 */
QPushButton#WinMinBtn {
    background-color: rgba(255, 255, 255, 118);
    color: #334155;
    border: 1px solid rgba(255, 255, 255, 195);
    border-radius: 15px;
    padding: 0px;
    font-size: 14px;
    font-weight: 700;
}
QPushButton#WinMinBtn:hover {
    background-color: rgba(255, 255, 255, 210);
    color: #0F172A;
}
QPushButton#WinCloseBtn {
    background-color: rgba(255, 255, 255, 118);
    color: #475569;
    border: 1px solid rgba(255, 255, 255, 195);
    border-radius: 15px;
    padding: 0px;
    font-size: 16px;
    font-weight: 600;
}
QPushButton#WinCloseBtn:hover {
    background-color: rgba(239, 68, 68, 225);
    color: #FFFFFF;
    border-color: rgba(239, 68, 68, 240);
}

/* 顶部标题区 */
#AppTitle {
    font-size: 20px;
    font-weight: 800;
    color: #0F172A;
    letter-spacing: 0.2px;
}
#AppSubtitle {
    font-size: 12px;
    color: #1E293B;
}
#FeatureChip {
    background-color: rgba(219, 234, 254, 175);
    color: #1D4ED8;
    border: 1px solid rgba(255, 255, 255, 210);
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
#FeatureChipGreen {
    background-color: rgba(209, 250, 229, 178);
    color: #047857;
    border: 1px solid rgba(255, 255, 255, 210);
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}

/* 玻璃卡片本身由 GlassCard/RootGlassPanel 自绘，QSS 保持透明避免覆盖渐变高光 */
#Card, #StatusPill, #IpaDropCard, #HistoryRow {
    background: transparent;
    border: none;
}

/* 顶部状态卡片文字 */
#StatusPillTitle {
    font-size: 11px;
    color: #1E293B;
    font-weight: 600;
}
#StatusPillValue {
    font-size: 14px;
    color: #0F172A;
    font-weight: 700;
}
#StatusPillSub {
    font-size: 11px;
    color: #1E293B;
}

/* IPA 拖拽卡片内部元素 */
#DropTitle {
    font-size: 15px;
    font-weight: 700;
    color: #0F172A;
}
#DropHint {
    font-size: 12px;
    color: #1E293B;
}
#IpaAppName {
    font-size: 18px;
    font-weight: 800;
    color: #0F172A;
}
#MetaChip {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 165), stop:1 rgba(241, 246, 255, 112));
    color: #0F172A;
    border-top: 1px solid rgba(255, 255, 255, 235);
    border-left: 1px solid rgba(255, 255, 255, 210);
    border-right: 1px solid rgba(255, 255, 255, 145);
    border-bottom: 1px solid rgba(15, 23, 42, 34);
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
#KeepDataTag {
    background-color: rgba(209, 250, 229, 192);
    color: #047857;
    border: 1px solid rgba(167, 243, 208, 220);
    border-radius: 8px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
#FirstSignTag {
    background-color: rgba(219, 234, 254, 196);
    color: #1D4ED8;
    border: 1px solid rgba(147, 197, 253, 220);
    border-radius: 8px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
#WarnTag {
    background-color: rgba(254, 243, 199, 196);
    color: #B45309;
    border: 1px solid rgba(252, 211, 77, 210);
    border-radius: 8px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
#BundleChip {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 148), stop:1 rgba(240, 246, 255, 98));
    color: #0F172A;
    border-top: 1px solid rgba(255, 255, 255, 225);
    border-left: 1px solid rgba(255, 255, 255, 195);
    border-right: 1px solid rgba(255, 255, 255, 135);
    border-bottom: 1px solid rgba(15, 23, 42, 30);
    border-radius: 9px;
    padding: 4px 10px;
    font-family: "Consolas", "Cascadia Mono", "Microsoft YaHei UI", monospace;
    font-size: 11px;
}
#QuickLoadBar {
    background-color: rgba(239, 246, 255, 178);
    border: 1px solid rgba(191, 219, 254, 210);
    border-radius: 10px;
}

/* 分段式模式选择器（毛玻璃轨道 + 白雾滑块） */
#SegmentedBar {
    background-color: rgba(255, 255, 255, 78);
    border: 1px solid rgba(255, 255, 255, 175);
    border-radius: 11px;
}
QPushButton#SegmentBtn {
    background-color: transparent;
    color: #1E293B;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 7px 14px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#SegmentBtn:hover {
    color: #0F172A;
    background-color: rgba(255, 255, 255, 72);
}
QPushButton#SegmentBtn:checked {
    background-color: rgba(255, 255, 255, 188);
    color: #0066EE;
    border: 1px solid rgba(255, 255, 255, 232);
    font-weight: 700;
}

/* 按钮体系：iOS 18 凸面玻璃胶囊 */
QPushButton {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 168), stop:1 rgba(235, 243, 255, 108));
    color: #0F172A;
    border-top: 1px solid rgba(255, 255, 255, 240);
    border-left: 1px solid rgba(255, 255, 255, 210);
    border-right: 1px solid rgba(255, 255, 255, 145);
    border-bottom: 1px solid rgba(15, 23, 42, 36);
    border-radius: 10px;
    padding: 6px 13px;
    font-weight: 600;
}
QPushButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 224), stop:1 rgba(242, 248, 255, 168));
    border-top-color: rgba(255, 255, 255, 255);
}
QPushButton:pressed {
    background-color: rgba(226, 236, 250, 210);
}
QPushButton:disabled {
    background-color: rgba(255, 255, 255, 92);
    color: #94A3B8;
    border-color: rgba(255, 255, 255, 140);
}

QPushButton#PrimaryButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(0, 122, 255, 236), stop:1 rgba(37, 99, 235, 236));
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 90);
    border-radius: 12px;
    font-size: 15px;
    font-weight: 700;
    padding: 12px 24px;
}
QPushButton#PrimaryButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(0, 108, 232, 248), stop:1 rgba(29, 78, 216, 248));
}
QPushButton#PrimaryButton:pressed {
    background: rgba(23, 73, 207, 250);
}
QPushButton#PrimaryButton:disabled {
    background: rgba(148, 163, 184, 150);
    color: rgba(255, 255, 255, 225);
    border-color: rgba(255, 255, 255, 110);
}

QPushButton#SecondaryBlueBtn {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(235, 245, 255, 225), stop:1 rgba(212, 232, 255, 175));
    color: #1D4ED8;
    border-top: 1px solid rgba(255, 255, 255, 235);
    border-left: 1px solid rgba(191, 219, 254, 220);
    border-right: 1px solid rgba(147, 197, 253, 180);
    border-bottom: 1px solid rgba(37, 99, 235, 72);
    border-radius: 10px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 700;
}
QPushButton#SecondaryBlueBtn:hover {
    background-color: rgba(219, 234, 254, 230);
    border-color: rgba(96, 165, 250, 235);
}

QPushButton#WarningButton {
    background-color: rgba(254, 243, 199, 215);
    color: #92400E;
    border: 1px solid rgba(252, 211, 77, 220);
    border-radius: 9px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 700;
}
QPushButton#WarningButton:hover {
    background-color: rgba(253, 230, 138, 235);
}

QPushButton#DangerGhostBtn {
    background-color: transparent;
    color: #DC2626;
    border: none;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 600;
    border-radius: 6px;
}
QPushButton#DangerGhostBtn:hover {
    background-color: rgba(254, 226, 226, 180);
}

QPushButton#GhostButton {
    background-color: transparent;
    color: #0066EE;
    border: none;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 600;
    border-radius: 6px;
}
QPushButton#GhostButton:hover {
    background-color: rgba(255, 255, 255, 145);
}

QPushButton#IconGhostBtn {
    background-color: transparent;
    color: #64748B;
    border: none;
    border-radius: 7px;
    padding: 2px 6px;
    font-size: 15px;
    font-weight: 600;
}
QPushButton#IconGhostBtn:hover {
    background-color: rgba(254, 226, 226, 195);
    color: #DC2626;
}

QPushButton#SmallRenewButton {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(240, 247, 255, 225), stop:1 rgba(214, 232, 255, 175));
    color: #1D4ED8;
    border-top: 1px solid rgba(255, 255, 255, 240);
    border-left: 1px solid rgba(191, 219, 254, 215);
    border-right: 1px solid rgba(147, 197, 253, 175);
    border-bottom: 1px solid rgba(37, 99, 235, 66);
    border-radius: 9px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 700;
}
QPushButton#SmallRenewButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(248, 252, 255, 245), stop:1 rgba(219, 234, 254, 215));
    border-color: rgba(96, 165, 250, 235);
}

QPushButton#PillActionButton {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 172), stop:1 rgba(235, 243, 255, 114));
    color: #0F172A;
    border-top: 1px solid rgba(255, 255, 255, 242);
    border-left: 1px solid rgba(255, 255, 255, 212);
    border-right: 1px solid rgba(255, 255, 255, 150);
    border-bottom: 1px solid rgba(15, 23, 42, 34);
    border-radius: 10px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#PillActionButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 230), stop:1 rgba(242, 248, 255, 178));
    border-top-color: rgba(255, 255, 255, 255);
}

/* 输入框与下拉框 */
QLineEdit, QComboBox {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 158), stop:1 rgba(242, 247, 255, 118));
    border-top: 1px solid rgba(255, 255, 255, 228);
    border-left: 1px solid rgba(255, 255, 255, 200);
    border-right: 1px solid rgba(255, 255, 255, 145);
    border-bottom: 1px solid rgba(15, 23, 42, 34);
    border-radius: 10px;
    padding: 7px 10px;
    color: #0F172A;
}
QLineEdit:hover, QComboBox:hover {
    background-color: rgba(255, 255, 255, 198);
    border-color: rgba(147, 197, 253, 220);
}
QLineEdit:focus, QComboBox:focus {
    background-color: rgba(255, 255, 255, 232);
    border: 1.5px solid #007AFF;
}
QLineEdit:disabled {
    background-color: rgba(241, 245, 249, 130);
    color: #94A3B8;
}
#AccountCard {
    background-color: rgba(248, 250, 254, 215);
    border: 1px solid rgba(219, 229, 244, 230);
    border-radius: 12px;
}
#TfaFrame {
    background-color: rgba(219, 234, 254, 155);
    border: 1px solid rgba(147, 197, 253, 215);
    border-radius: 11px;
}

QComboBox::drop-down {
    border: none;
    width: 26px;
}
QComboBox::down-arrow {
    image: url("__CHEVRON_SVG__");
    width: 11px;
    height: 11px;
}

/* 复选框 */
QCheckBox {
    spacing: 8px;
    color: #1E293B;
    font-size: 12px;
    font-weight: 600;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1.5px solid rgba(100, 116, 139, 175);
    background-color: rgba(255, 255, 255, 185);
}
QCheckBox::indicator:hover {
    border-color: #007AFF;
}
QCheckBox::indicator:checked {
    border: 1.5px solid #007AFF;
    background-color: #007AFF;
    image: url("__CHECK_SVG__");
}

/* 主进度条 */
QProgressBar {
    background-color: rgba(255, 255, 255, 135);
    border: 1px solid rgba(255, 255, 255, 185);
    border-radius: 4px;
    min-height: 7px;
    max-height: 7px;
    text-align: center;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #007AFF, stop:1 #10B981);
    border-radius: 3px;
}

/* 7 天寿命微条 */
QProgressBar#LifeBarOk, QProgressBar#LifeBarWarn, QProgressBar#LifeBarExpired {
    background-color: rgba(255, 255, 255, 140);
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
    min-width: 66px;
    max-width: 66px;
}
QProgressBar#LifeBarOk::chunk {
    background-color: #10B981;
    border-radius: 2px;
}
QProgressBar#LifeBarWarn::chunk {
    background-color: #F59E0B;
    border-radius: 2px;
}
QProgressBar#LifeBarExpired::chunk {
    background-color: #EF4444;
    border-radius: 2px;
}

/* 半透明暗色终端日志抽屉 */
QPlainTextEdit#LogViewer {
    background-color: rgba(11, 18, 32, 198);
    color: #E2E8F0;
    border: 1px solid rgba(255, 255, 255, 48);
    border-radius: 11px;
    padding: 9px 11px;
    font-family: "Consolas", "Cascadia Mono", "Microsoft YaHei UI", monospace;
    font-size: 11px;
}

/* 历史续签列表 */
#SectionTitle {
    font-size: 13px;
    font-weight: 800;
    color: #0F172A;
}
#BadgeOk {
    background-color: rgba(209, 250, 229, 192);
    color: #047857;
    border: 1px solid rgba(167, 243, 208, 220);
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
#BadgeWarn {
    background-color: rgba(254, 243, 199, 198);
    color: #B45309;
    border: 1px solid rgba(252, 211, 77, 220);
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
#BadgeExpired {
    background-color: rgba(254, 226, 226, 198);
    color: #B91C1C;
    border: 1px solid rgba(252, 165, 165, 220);
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
#BadgeSaved {
    background-color: rgba(224, 231, 255, 198);
    color: #4338CA;
    border: 1px solid rgba(199, 210, 254, 220);
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}

QScrollArea {
    border: none;
    background: transparent;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px 0;
}
QScrollBar::handle:vertical {
    background: rgba(100, 116, 139, 95);
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QSizeGrip {
    background: transparent;
}

QDialog {
    background: transparent;
}
""".replace("__CHECK_SVG__", _CHECK_SVG).replace("__CHEVRON_SVG__", _CHEVRON_SVG)
