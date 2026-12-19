"""底部折叠式苹果小工具栏（纯图标按钮 + 展开后 Liquid Glass 工具抽屉）。

包含 3 个小工具，均采用 2x HiDPI QPainter 自绘矢量图标（零 emoji）：
- specs：连接设备硬件体检（屏幕 / 处理器 / 内存 / 固态 / 电池健康度 / 循环次数 / 保修 / 系统版本）
- sideload：手机自签应用与免费账号 3 应用槽位检测
- power：USB 锁屏 / 重启 / 关机与硬件标识（UDID / 序列号 / Wi-Fi MAC / ECID）一键复制
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.apple_device_tools import (
    CHECK_COVERAGE_URL,
    DeviceHardwareReport,
    DevicePowerWorker,
    DeviceReportWorker,
    SideloadQuotaReport,
    SideloadScanWorker,
)
from ui.widgets import GlassCard


def make_toolbox_icon(kind: str, color: str = "#1E293B", size: int = 18) -> QIcon:
    """绘制 2x HiDPI 苹果小工具矢量图标。"""

    def _render(col: QColor) -> QPixmap:
        px = max(16, int(size * 2))
        canvas = QPixmap(px, px)
        canvas.fill(Qt.GlobalColor.transparent)
        canvas.setDevicePixelRatio(2.0)

        s = float(size)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        lw = max(1.35, s * 0.09)
        pen = QPen(col, lw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        if kind == "specs":
            # 圆角 iPhone 机身 + 灵动岛 + 底部微芯片横线
            p.drawRoundedRect(QRectF(s * 0.24, s * 0.10, s * 0.52, s * 0.80), s * 0.11, s * 0.11)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(s * 0.40, s * 0.18, s * 0.20, s * 0.055), s * 0.028, s * 0.028)
            p.setPen(QPen(col, max(1.2, s * 0.08), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(s * 0.36, s * 0.42), QPointF(s * 0.64, s * 0.42))
            p.drawLine(QPointF(s * 0.36, s * 0.55), QPointF(s * 0.56, s * 0.55))
            p.drawLine(QPointF(s * 0.36, s * 0.68), QPointF(s * 0.64, s * 0.68))

        elif kind == "sideload":
            # 2×2 应用网格（右上角为加号突出槽位概念）
            r = s * 0.10
            p.drawRoundedRect(QRectF(s * 0.14, s * 0.14, s * 0.30, s * 0.30), r, r)
            p.drawRoundedRect(QRectF(s * 0.14, s * 0.56, s * 0.30, s * 0.30), r, r)
            p.drawRoundedRect(QRectF(s * 0.56, s * 0.56, s * 0.30, s * 0.30), r, r)
            p.drawLine(QPointF(s * 0.71, s * 0.17), QPointF(s * 0.71, s * 0.41))
            p.drawLine(QPointF(s * 0.59, s * 0.29), QPointF(s * 0.83, s * 0.29))

        elif kind == "power":
            # 标准电源键弧线 + 顶部竖线
            arc_rect = QRectF(s * 0.18, s * 0.22, s * 0.64, s * 0.64)
            p.drawArc(arc_rect, 128 * 16, 284 * 16)
            p.drawLine(QPointF(s * 0.50, s * 0.12), QPointF(s * 0.50, s * 0.46))

        elif kind == "refresh":
            arc_rect = QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68)
            p.drawArc(arc_rect, 45 * 16, 280 * 16)
            tip = QPointF(s * 0.76, s * 0.27)
            p.drawLine(tip, QPointF(s * 0.60, s * 0.27))
            p.drawLine(tip, QPointF(s * 0.76, s * 0.12))

        elif kind == "copy":
            p.drawRoundedRect(QRectF(s * 0.34, s * 0.34, s * 0.50, s * 0.52), s * 0.10, s * 0.10)
            path = QPainterPath()
            path.moveTo(s * 0.66, s * 0.28)
            path.lineTo(s * 0.66, s * 0.22)
            path.quadTo(s * 0.66, s * 0.14, s * 0.58, s * 0.14)
            path.lineTo(s * 0.24, s * 0.14)
            path.quadTo(s * 0.16, s * 0.14, s * 0.16, s * 0.22)
            path.lineTo(s * 0.16, s * 0.58)
            path.quadTo(s * 0.16, s * 0.66, s * 0.24, s * 0.66)
            path.lineTo(s * 0.30, s * 0.66)
            p.drawPath(path)

        elif kind == "warranty":
            # 盾牌 + 对勾
            shield = QPainterPath()
            shield.moveTo(s * 0.50, s * 0.11)
            shield.lineTo(s * 0.82, s * 0.24)
            shield.lineTo(s * 0.82, s * 0.49)
            shield.quadTo(s * 0.82, s * 0.75, s * 0.50, s * 0.89)
            shield.quadTo(s * 0.18, s * 0.75, s * 0.18, s * 0.49)
            shield.lineTo(s * 0.18, s * 0.24)
            shield.closeSubpath()
            p.drawPath(shield)
            chk = QPainterPath()
            chk.moveTo(s * 0.35, s * 0.50)
            chk.lineTo(s * 0.46, s * 0.61)
            chk.lineTo(s * 0.66, s * 0.39)
            p.drawPath(chk)

        elif kind == "collapse":
            # 向下收起尖括号
            chev = QPainterPath()
            chev.moveTo(s * 0.22, s * 0.36)
            chev.lineTo(s * 0.50, s * 0.66)
            chev.lineTo(s * 0.78, s * 0.36)
            p.drawPath(chev)

        elif kind == "sleep":
            # 月牙图标
            moon = QPainterPath()
            moon.moveTo(s * 0.62, s * 0.16)
            moon.cubicTo(s * 0.30, s * 0.22, s * 0.20, s * 0.58, s * 0.46, s * 0.79)
            moon.cubicTo(s * 0.64, s * 0.90, s * 0.82, s * 0.78, s * 0.85, s * 0.62)
            moon.cubicTo(s * 0.64, s * 0.72, s * 0.44, s * 0.52, s * 0.54, s * 0.29)
            moon.quadTo(s * 0.57, s * 0.21, s * 0.62, s * 0.16)
            moon.closeSubpath()
            p.drawPath(moon)

        elif kind == "restart":
            arc_rect = QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64)
            p.drawArc(arc_rect, 110 * 16, 290 * 16)
            p.drawLine(QPointF(s * 0.42, s * 0.18), QPointF(s * 0.56, s * 0.10))
            p.drawLine(QPointF(s * 0.42, s * 0.18), QPointF(s * 0.56, s * 0.28))

        p.end()
        return canvas

    icon = QIcon()
    icon.addPixmap(_render(QColor(color)), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(_render(QColor("#FFFFFF")), QIcon.Mode.Normal, QIcon.State.On)
    icon.addPixmap(_render(QColor(148, 163, 184, 180)), QIcon.Mode.Disabled)
    return icon


class ToolboxIconButton(QPushButton):
    """32x32 纯图标液态玻璃小工具按钮（正常收起态零文字噪音）。"""

    def __init__(self, tool_key: str, icon_kind: str, tooltip: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.tool_key = tool_key
        self._hovered = False
        self.setCheckable(True)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setIcon(make_toolbox_icon(icon_kind, "#1E293B", 16))
        self.setIconSize(QSize(16, 16))
        self.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0px; }")

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.0, 1.0, float(self.width() - 2), float(self.height() - 2))
        radius = 10.5

        if self.isChecked():
            grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
            grad.setColorAt(0.0, QColor(14, 140, 255, 240))
            grad.setColorAt(1.0, QColor(29, 78, 216, 240))
            p.setPen(QPen(QColor(255, 255, 255, 165), 1.0))
            p.setBrush(grad)
            p.drawRoundedRect(rect, radius, radius)
            sheen = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.center().y())
            sheen.setColorAt(0.0, QColor(255, 255, 255, 95))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(sheen)
            p.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -rect.height() * 0.45), 9.0, 9.0)
        else:
            alpha_top = 198 if self._hovered else 118
            alpha_bot = 148 if self._hovered else 76
            grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
            grad.setColorAt(0.0, QColor(255, 255, 255, alpha_top))
            grad.setColorAt(1.0, QColor(232, 242, 255, alpha_bot))
            p.setPen(QPen(QColor(255, 255, 255, 232 if self._hovered else 175), 1.0))
            p.setBrush(grad)
            p.drawRoundedRect(rect, radius, radius)

            p.setPen(QPen(QColor(15, 23, 42, 30), 0.9))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        p.end()
        super().paintEvent(event)


class AppleToolboxBar(QWidget):
    """底部左侧纯图标工具入口条（默认仅展示 3 个小图标，点击展开/收起）。"""

    tool_toggled = Signal(str)  # "" 表示全部收起，否则为 "specs" | "sideload" | "power"

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._active_key: str = ""
        self._buttons: dict[str, ToolboxIconButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)

        specs = [
            ("specs", "specs", "设备硬件体检（屏幕 / 处理器 / 内存 / 固态 / 电池 / 循环 / 保修）"),
            ("sideload", "sideload", "自签应用与 3 个安装槽位检测"),
            ("power", "power", "电源控制与硬件标识复制"),
        ]
        for key, icon_kind, tip in specs:
            btn = ToolboxIconButton(key, icon_kind, tip, self)
            btn.clicked.connect(lambda _chk, k=key: self._on_btn_clicked(k))
            self._buttons[key] = btn
            layout.addWidget(btn)

    def _on_btn_clicked(self, key: str) -> None:
        if self._active_key == key:
            self.clear_active()
            self.tool_toggled.emit("")
        else:
            self.set_active(key)
            self.tool_toggled.emit(key)

    def set_active(self, key: str) -> None:
        self._active_key = key
        for k, btn in self._buttons.items():
            btn.blockSignals(True)
            btn.setChecked(k == key)
            btn.blockSignals(False)
            btn.update()

    def clear_active(self) -> None:
        self.set_active("")


class SpecTileWidget(QFrame):
    """设备硬件体检卡片内单个参数小格。"""

    def __init__(self, label: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet(
            "SpecTileWidget {"
            "  background-color: rgba(255, 255, 255, 118);"
            "  border-top: 1px solid rgba(255, 255, 255, 225);"
            "  border-left: 1px solid rgba(255, 255, 255, 190);"
            "  border-right: 1px solid rgba(255, 255, 255, 130);"
            "  border-bottom: 1px solid rgba(15, 23, 42, 24);"
            "  border-radius: 10px;"
            "}"
        )
        self.setFixedHeight(52)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._raw_value = "--"
        self._raw_detail = ""

        col = QVBoxLayout(self)
        col.setContentsMargins(9, 5, 9, 5)
        col.setSpacing(1)

        self._title_lbl = QLabel(label)
        self._title_lbl.setStyleSheet("font-size: 10px; color: #475569; font-weight: 700; background: transparent; border: none;")
        self._val_lbl = QLabel("--")
        self._val_lbl.setStyleSheet("font-size: 11.5px; color: #0F172A; font-weight: 800; background: transparent; border: none;")
        self._sub_lbl = QLabel("")
        self._sub_lbl.setStyleSheet("font-size: 10px; color: #334155; background: transparent; border: none;")

        col.addWidget(self._title_lbl)
        col.addWidget(self._val_lbl)
        col.addWidget(self._sub_lbl)

    def _update_elided(self) -> None:
        avail = max(40, self.width() - 20)
        self._val_lbl.setText(self._val_lbl.fontMetrics().elidedText(self._raw_value, Qt.TextElideMode.ElideRight, avail))
        self._sub_lbl.setText(self._sub_lbl.fontMetrics().elidedText(self._raw_detail, Qt.TextElideMode.ElideRight, avail))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_elided()

    def set_data(self, value: str, detail: str = "", value_color: str = "#0F172A") -> None:
        self._raw_value = value or "--"
        self._raw_detail = detail or ""
        self._val_lbl.setStyleSheet(
            f"font-size: 11.5px; color: {value_color}; font-weight: 800; background: transparent; border: none;"
        )
        self._update_elided()
        tip = f"{self._title_lbl.text()}：{self._raw_value}"
        if self._raw_detail:
            tip += f"\n{self._raw_detail}"
        self.setToolTip(tip)


class AppleToolboxDrawer(GlassCard):
    """底部可折叠 Liquid Glass 苹果小工具抽屉（默认隐藏，点击图标才展开）。"""

    collapse_requested = Signal()

    def __init__(
        self,
        device_udid_provider: Optional[Callable[[], Optional[str]]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(radius=18.0, alpha_top=122, alpha_bottom=88, parent=parent)
        self.setObjectName("Card")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.device_udid_provider = device_udid_provider

        self._active_tool: str = ""
        self._last_report: Optional[DeviceHardwareReport] = None
        self._last_loaded_udid: Optional[str] = None
        self._report_worker: Optional[DeviceReportWorker] = None
        self._sideload_worker: Optional[SideloadScanWorker] = None
        self._power_worker: Optional[DevicePowerWorker] = None

        self._build_ui()
        self.setVisible(False)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 8, 14, 8)
        root.setSpacing(6)

        # 顶部工具标题与快捷动作行
        hdr = QHBoxLayout()
        hdr.setSpacing(8)

        self._hdr_icon_lbl = QLabel()
        self._hdr_icon_lbl.setFixedSize(16, 16)
        self._hdr_icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        hdr.addWidget(self._hdr_icon_lbl)

        self._hdr_title = QLabel("连接设备硬件体检")
        self._hdr_title.setStyleSheet("font-size: 13px; font-weight: 800; color: #0F172A;")
        hdr.addWidget(self._hdr_title)

        self._hdr_sub = QLabel("未读取")
        self._hdr_sub.setStyleSheet("font-size: 11px; color: #334155;")
        hdr.addWidget(self._hdr_sub, 1)

        self._warranty_btn = QPushButton(" 查官网保修")
        self._warranty_btn.setIcon(make_toolbox_icon("warranty", "#1D4ED8", 13))
        self._warranty_btn.setIconSize(QSize(13, 13))
        self._warranty_btn.setObjectName("GhostButton")
        self._warranty_btn.setFixedHeight(25)
        self._warranty_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._warranty_btn.clicked.connect(self._open_apple_coverage)
        hdr.addWidget(self._warranty_btn)

        self._copy_report_btn = QPushButton(" 复制报告")
        self._copy_report_btn.setIcon(make_toolbox_icon("copy", "#1D4ED8", 13))
        self._copy_report_btn.setIconSize(QSize(13, 13))
        self._copy_report_btn.setObjectName("GhostButton")
        self._copy_report_btn.setFixedHeight(25)
        self._copy_report_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_report_btn.clicked.connect(self._copy_hardware_report)
        hdr.addWidget(self._copy_report_btn)

        self._refresh_btn = QPushButton(" 刷新")
        self._refresh_btn.setIcon(make_toolbox_icon("refresh", "#0F172A", 13))
        self._refresh_btn.setIconSize(QSize(13, 13))
        self._refresh_btn.setObjectName("PillActionButton")
        self._refresh_btn.setFixedHeight(25)
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self.refresh_active_tool)
        hdr.addWidget(self._refresh_btn)

        collapse_btn = QPushButton()
        collapse_btn.setIcon(make_toolbox_icon("collapse", "#475569", 14))
        collapse_btn.setIconSize(QSize(14, 14))
        collapse_btn.setToolTip("收起小工具")
        collapse_btn.setObjectName("IconGhostBtn")
        collapse_btn.setFixedSize(25, 25)
        collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        collapse_btn.clicked.connect(self.collapse_requested.emit)
        hdr.addWidget(collapse_btn)

        root.addLayout(hdr)

        self._stack = QStackedWidget()
        self._stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._stack.setFixedHeight(114)

        self._stack.addWidget(self._build_specs_page())
        self._stack.addWidget(self._build_sideload_page())
        self._stack.addWidget(self._build_power_page())
        root.addWidget(self._stack)

    def _build_specs_page(self) -> QWidget:
        page = QWidget()
        page.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 1, 0, 1)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)

        self._spec_tiles: dict[str, SpecTileWidget] = {}
        ordered = [
            ("screen", "屏幕", 0, 0),
            ("cpu", "处理器", 0, 1),
            ("ram", "内存", 0, 2),
            ("storage", "固态", 0, 3),
            ("battery", "电池健康度", 1, 0),
            ("cycles", "循环次数", 1, 1),
            ("warranty", "保修", 1, 2),
            ("os", "系统版本", 1, 3),
        ]
        for key, label, r, c in ordered:
            tile = SpecTileWidget(label)
            self._spec_tiles[key] = tile
            grid.addWidget(tile, r, c)
        for c in range(4):
            grid.setColumnStretch(c, 1)
        return page

    def _build_sideload_page(self) -> QWidget:
        page = QWidget()
        page.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 2, 0, 2)
        col.setSpacing(7)

        quota_row = QHBoxLayout()
        self._quota_lbl = QLabel("自签应用槽位：待检测")
        self._quota_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #0F172A;")
        self._quota_bar = QProgressBar()
        self._quota_bar.setRange(0, 3)
        self._quota_bar.setValue(0)
        self._quota_bar.setTextVisible(False)
        self._quota_bar.setFixedHeight(8)
        self._quota_bar.setFixedWidth(180)
        quota_row.addWidget(self._quota_lbl)
        quota_row.addStretch()
        quota_row.addWidget(self._quota_bar)
        col.addLayout(quota_row)

        self._sideload_scroll = QScrollArea()
        self._sideload_scroll.setWidgetResizable(True)
        self._sideload_scroll.setFixedHeight(80)
        self._sideload_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._sideload_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._sideload_scroll.viewport().setAutoFillBackground(False)
        self._sideload_scroll.viewport().setStyleSheet("background: transparent;")
        self._sideload_container = QWidget()
        self._sideload_container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._sideload_container.setStyleSheet("background: transparent;")
        self._sideload_list_l = QVBoxLayout(self._sideload_container)
        self._sideload_list_l.setContentsMargins(0, 0, 4, 0)
        self._sideload_list_l.setSpacing(5)
        self._sideload_scroll.setWidget(self._sideload_container)
        col.addWidget(self._sideload_scroll)
        return page

    def _build_power_page(self) -> QWidget:
        page = QWidget()
        page.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 2, 0, 0)
        col.setSpacing(6)

        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self._sleep_btn = QPushButton(" 锁屏息屏")
        self._sleep_btn.setIcon(make_toolbox_icon("sleep", "#0F172A", 14))
        self._sleep_btn.setIconSize(QSize(14, 14))
        self._sleep_btn.setFixedHeight(32)
        self._sleep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sleep_btn.clicked.connect(lambda: self._run_power_action("sleep"))

        self._restart_btn = QPushButton(" 重启设备")
        self._restart_btn.setIcon(make_toolbox_icon("restart", "#B45309", 14))
        self._restart_btn.setIconSize(QSize(14, 14))
        self._restart_btn.setFixedHeight(32)
        self._restart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._restart_btn.clicked.connect(lambda: self._run_power_action("restart"))

        self._shutdown_btn = QPushButton(" 关机")
        self._shutdown_btn.setIcon(make_toolbox_icon("power", "#DC2626", 14))
        self._shutdown_btn.setIconSize(QSize(14, 14))
        self._shutdown_btn.setFixedHeight(32)
        self._shutdown_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._shutdown_btn.clicked.connect(lambda: self._run_power_action("shutdown"))

        act_row.addWidget(self._sleep_btn, 1)
        act_row.addWidget(self._restart_btn, 1)
        act_row.addWidget(self._shutdown_btn, 1)
        col.addLayout(act_row)

        id_label = QLabel("一键复制硬件标识（自动从已连接设备读取）")
        id_label.setStyleSheet("font-size: 10.5px; font-weight: 700; color: #334155;")
        col.addWidget(id_label)

        id_row = QHBoxLayout()
        id_row.setSpacing(8)
        self._id_btns: dict[str, QPushButton] = {}
        for key, text in [
            ("udid", "复制 UDID"),
            ("serial_number", "复制序列号"),
            ("wifi_mac", "复制 Wi-Fi MAC"),
            ("ecid", "复制 ECID"),
        ]:
            b = QPushButton(text)
            b.setObjectName("PillActionButton")
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, k=key: self._copy_identifier(k))
            self._id_btns[key] = b
            id_row.addWidget(b, 1)
        col.addLayout(id_row)

        self._power_status_lbl = QLabel("")
        self._power_status_lbl.setFixedHeight(16)
        self._power_status_lbl.setStyleSheet("font-size: 10.5px; color: #1D4ED8; font-weight: 600;")
        col.addWidget(self._power_status_lbl)
        return page

    # ── 对外接口 ──
    def active_tool(self) -> str:
        return self._active_tool

    def show_tool(self, tool_key: str) -> None:
        if not tool_key:
            self._active_tool = ""
            self.setVisible(False)
            return

        self._active_tool = tool_key
        is_specs = tool_key == "specs"
        is_sideload = tool_key == "sideload"
        self._warranty_btn.setVisible(is_specs)
        self._copy_report_btn.setVisible(is_specs)
        self._refresh_btn.setVisible(True)

        if is_specs:
            self._hdr_icon_lbl.setPixmap(make_toolbox_icon("specs", "#1D4ED8", 16).pixmap(QSize(16, 16)))
            self._hdr_title.setText("连接设备硬件体检")
            self._stack.setCurrentIndex(0)
        elif is_sideload:
            self._hdr_icon_lbl.setPixmap(make_toolbox_icon("sideload", "#1D4ED8", 16).pixmap(QSize(16, 16)))
            self._hdr_title.setText("自签应用与槽位检测")
            self._stack.setCurrentIndex(1)
        else:
            self._hdr_icon_lbl.setPixmap(make_toolbox_icon("power", "#1D4ED8", 16).pixmap(QSize(16, 16)))
            self._hdr_title.setText("设备控制与硬件标识")
            self._stack.setCurrentIndex(2)

        self.setVisible(True)
        self.refresh_active_tool()

    def on_connected_device_changed(self, udid: Optional[str]) -> None:
        if not self.isVisible() or not self._active_tool:
            return
        if udid != self._last_loaded_udid:
            self.refresh_active_tool()

    def _current_udid(self) -> Optional[str]:
        return self.device_udid_provider() if self.device_udid_provider else None

    def refresh_active_tool(self) -> None:
        udid = self._current_udid()
        self._last_loaded_udid = udid
        if self._active_tool in ("specs", "power"):
            self._start_hardware_report(udid)
        elif self._active_tool == "sideload":
            self._start_sideload_scan(udid)

    # ── 硬件报告异步加载 ──
    def _start_hardware_report(self, udid: Optional[str]) -> None:
        if self._report_worker and self._report_worker.isRunning():
            return
        self._hdr_sub.setText("正在读取 USB 硬件信息...")
        self._refresh_btn.setEnabled(False)
        self._report_worker = DeviceReportWorker(target_udid=udid, parent=self)
        self._report_worker.finished_signal.connect(self._on_hardware_report_ready)
        self._report_worker.start()

    def _on_hardware_report_ready(self, report: DeviceHardwareReport) -> None:
        w = self._report_worker
        self._report_worker = None
        if w is not None:
            w.wait(500)
            w.deleteLater()
        self._refresh_btn.setEnabled(True)
        self.apply_hardware_report(report)

    def apply_hardware_report(self, report: DeviceHardwareReport) -> None:
        """应用硬件体检结果（亦便于自动化 UI 测试直接注入）。"""
        self._last_report = report
        if not report.ok:
            self._hdr_sub.setText(report.error or "未检测到设备")
            for tile in self._spec_tiles.values():
                tile.set_data("--", "连接并信任 iPhone 后刷新")
            return

        title_parts = [p for p in [report.device_name, report.marketing_name] if p]
        self._hdr_sub.setText(" · ".join(title_parts) if title_parts else report.product_type)

        self._spec_tiles["screen"].set_data(report.screen_value, report.screen_detail)
        self._spec_tiles["cpu"].set_data(report.cpu_value, report.cpu_detail)
        self._spec_tiles["ram"].set_data(report.ram_value, report.ram_detail)
        self._spec_tiles["storage"].set_data(report.storage_value, report.storage_detail)

        bat_color = "#047857"
        if report.battery_health_value.endswith("%"):
            try:
                pct = float(report.battery_health_value[:-1])
                if pct < 80.0:
                    bat_color = "#B91C1C"
                elif pct < 88.0:
                    bat_color = "#B45309"
            except ValueError:
                bat_color = "#0F172A"
        else:
            bat_color = "#475569"
        self._spec_tiles["battery"].set_data(
            report.battery_health_value, report.battery_health_detail, value_color=bat_color
        )
        self._spec_tiles["cycles"].set_data(report.cycle_count_value, report.cycle_count_detail)
        self._spec_tiles["warranty"].set_data(report.warranty_value, report.warranty_detail)
        os_val = f"iOS {report.os_version}" if report.os_version else "--"
        os_sub = f"Build {report.build_version}" if report.build_version else report.product_type
        self._spec_tiles["os"].set_data(os_val, os_sub)

        # 同步标识按钮可用状态
        mapping = {
            "udid": report.udid,
            "serial_number": report.serial_number,
            "wifi_mac": report.wifi_mac,
            "ecid": report.ecid,
        }
        for k, val in mapping.items():
            btn = self._id_btns.get(k)
            if btn:
                btn.setEnabled(bool(val))
                btn.setToolTip(val or "当前未读取到此标识")

    # ── 自签槽位扫描 ──
    def _start_sideload_scan(self, udid: Optional[str]) -> None:
        if self._sideload_worker and self._sideload_worker.isRunning():
            return
        self._hdr_sub.setText("正在扫描手机已安装应用...")
        self._refresh_btn.setEnabled(False)
        self._sideload_worker = SideloadScanWorker(target_udid=udid, parent=self)
        self._sideload_worker.finished_signal.connect(self._on_sideload_scan_ready)
        self._sideload_worker.start()

    def _on_sideload_scan_ready(self, report: SideloadQuotaReport) -> None:
        w = self._sideload_worker
        self._sideload_worker = None
        if w is not None:
            w.wait(500)
            w.deleteLater()
        self._refresh_btn.setEnabled(True)
        self.apply_sideload_report(report)

    def apply_sideload_report(self, report: SideloadQuotaReport) -> None:
        while self._sideload_list_l.count():
            item = self._sideload_list_l.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        if not report.ok:
            self._hdr_sub.setText(report.error)
            self._quota_lbl.setText("自签应用槽位：暂不可用")
            self._quota_bar.setValue(0)
            empty = QLabel(report.error)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 11px; color: #475569; padding: 20px 0;")
            self._sideload_list_l.addWidget(empty)
            self._sideload_list_l.addStretch()
            return

        used = report.used_slots
        remain = max(0, report.max_slots - used)
        self._quota_bar.setMaximum(max(report.max_slots, used))
        self._quota_bar.setValue(used)
        self._quota_lbl.setText(f"已占槽位：{used} / {report.max_slots}（剩余 {remain} 个免费安装位）")
        self._hdr_sub.setText(f"共检测到 {used} 个开发/自签应用")

        if not report.apps:
            empty = QLabel("当前手机未检测到侧载/开发签名应用，3 个免费名额全部可用。")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 11px; color: #047857; font-weight: 600; padding: 20px 0;")
            self._sideload_list_l.addWidget(empty)
            self._sideload_list_l.addStretch()
            return

        for app in report.apps:
            row = QFrame()
            row.setStyleSheet(
                "QFrame { background-color: rgba(255,255,255,112); border: 1px solid rgba(255,255,255,180); border-radius: 8px; }"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 4, 10, 4)
            rl.setSpacing(8)
            name_lbl = QLabel(app.name)
            name_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
            bid_lbl = QLabel(app.bundle_id)
            bid_lbl.setStyleSheet("font-size: 10px; color: #334155; border: none; background: transparent;")
            ver_lbl = QLabel(f"v{app.version}" if app.version else "")
            ver_lbl.setStyleSheet("font-size: 10px; color: #1D4ED8; font-weight: 700; border: none; background: transparent;")
            rl.addWidget(name_lbl)
            rl.addWidget(bid_lbl, 1)
            rl.addWidget(ver_lbl)
            self._sideload_list_l.addWidget(row)
        self._sideload_list_l.addStretch()

    # ── 快捷动作 ──
    def _open_apple_coverage(self) -> None:
        if self._last_report and self._last_report.serial_number:
            QApplication.clipboard().setText(self._last_report.serial_number)
            self._hdr_sub.setText(f"已复制序列号 {self._last_report.serial_number}，请在网页粘贴查询")
        QDesktopServices.openUrl(QUrl(CHECK_COVERAGE_URL))

    def _copy_hardware_report(self) -> None:
        if not self._last_report or not self._last_report.ok:
            return
        QApplication.clipboard().setText(self._last_report.to_clipboard_text())
        self._copy_report_btn.setText(" 已复制")
        QTimer.singleShot(1400, lambda: self._copy_report_btn.setText(" 复制报告"))

    def _copy_identifier(self, field_name: str) -> None:
        if not self._last_report:
            return
        val = str(getattr(self._last_report, field_name, "") or "")
        if not val:
            return
        QApplication.clipboard().setText(val)
        labels = {"udid": "UDID", "serial_number": "序列号", "wifi_mac": "Wi-Fi MAC", "ecid": "ECID"}
        self._power_status_lbl.setText(f"已复制 {labels.get(field_name, field_name)}：{val}")
        QTimer.singleShot(2400, lambda: self._power_status_lbl.setText(""))

    def _run_power_action(self, action: str) -> None:
        if self._power_worker and self._power_worker.isRunning():
            return
        if action in ("restart", "shutdown"):
            label = "重启" if action == "restart" else "关机"
            ret = QMessageBox.question(self, f"确认{label}", f"确定向已连接的 iPhone 发送「{label}」指令吗？")
            if ret != QMessageBox.StandardButton.Yes:
                return
        self._power_status_lbl.setText("正在向设备发送指令...")
        self._sleep_btn.setEnabled(False)
        self._restart_btn.setEnabled(False)
        self._shutdown_btn.setEnabled(False)
        self._power_worker = DevicePowerWorker(self._current_udid(), action, parent=self)
        self._power_worker.finished_signal.connect(self._on_power_action_done)
        self._power_worker.start()

    def _on_power_action_done(self, ok: bool, msg: str) -> None:
        w = self._power_worker
        self._power_worker = None
        if w is not None:
            w.wait(500)
            w.deleteLater()
        self._sleep_btn.setEnabled(True)
        self._restart_btn.setEnabled(True)
        self._shutdown_btn.setEnabled(True)
        color = "#047857" if ok else "#B91C1C"
        self._power_status_lbl.setStyleSheet(f"font-size: 11px; color: {color}; font-weight: 600;")
        self._power_status_lbl.setText(msg)

    def shutdown_workers(self) -> None:
        for attr in ("_report_worker", "_sideload_worker", "_power_worker"):
            w = getattr(self, attr, None)
            if w is not None and w.isRunning():
                w.wait(800)
