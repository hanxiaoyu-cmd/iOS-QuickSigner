"""主窗口：半透明毛玻璃桌面设计、折叠式进度抽屉、智能识别下签/续签与无感凭证续期。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.account_store import (
    AccountState,
    RenewRecord,
    has_signing_history,
    load_account_state,
    load_history,
    load_ui_prefs,
    record_renewal,
    remove_history_record,
    resolve_target_bundle_id,
    save_ui_prefs,
)
from core.driver_installer import DriverInstallWorker
from core.ipa_parser import IpaInfo, parse_ipa
from core.signer_engine import RenewWorker
from core.usbmux import (
    IosDevice,
    check_amds_service,
    list_connected_devices,
    start_amds_service_elevated,
)
from ui.dialogs import (
    AccountManageDialog,
    AppleLoginDialog,
    Quick2FADialog,
    format_account_display,
)
from ui.toolbox_widgets import AppleToolboxBar, AppleToolboxDrawer
from ui.widgets import (
    BrandLogoWidget,
    ConnectedStepper,
    GlassCard,
    HistoryRowWidget,
    IpaDropCard,
    LiquidPrimaryButton,
    RootGlassPanel,
    StatusIconBadge,
    make_action_icon,
    make_vector_icon_label,
)
from ui.win_glass import GlassUnderlayManager


class MainWindow(QMainWindow):
    def __init__(self, auto_restore_ipa: bool = True, prefer_composition_glass: bool = True):
        super().__init__()
        self.setWindowTitle("iOS 极速签发助手")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(796, 608)
        self.resize(844, 686)

        self._glass_applied = False
        self._prefer_composition_glass = prefer_composition_glass
        self._current_ipa: Optional[IpaInfo] = None
        self._active_task_is_renewal: bool = False
        self._account_state: AccountState = load_account_state()
        self._devices: list[IosDevice] = []
        self._amds_status: str = "UNKNOWN"
        self._worker: Optional[RenewWorker] = None
        self._driver_worker: Optional[DriverInstallWorker] = None
        self._compact_height_before_toolbox: Optional[int] = None
        self._prefs = load_ui_prefs()

        self._build_ui()
        self._refresh_account_ui()
        self._refresh_history_ui()
        self._refresh_devices()
        self._refresh_sign_action_labels()

        if auto_restore_ipa:
            self._auto_restore_last_ipa()

        # 每 3 秒自动检测一次连接状态（签名过程中跳过）
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self._on_poll_tick)
        self._poll_timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._underlay_mgr.sync()
        QTimer.singleShot(30, self._underlay_mgr.sync)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos_y = event.position().y()
            child = self.childAt(event.position().toPoint())
            # 点击顶部标题栏或空白玻璃底板时触发原生平滑拖拽（避开按钮点击）
            if (
                (pos_y <= 104 and not isinstance(child, QPushButton))
                or child is self._root_panel
                or child is self._header_card
                or child is None
            ):
                wh = self.windowHandle()
                if wh is not None:
                    wh.startSystemMove()
                    event.accept()
                    return
        super().mousePressEvent(event)

    def _build_ui(self) -> None:
        self._root_panel = RootGlassPanel(radius=24.0, feather=44, fill_alpha=96)
        self.setCentralWidget(self._root_panel)

        main_layout = QVBoxLayout(self._root_panel)
        main_layout.setContentsMargins(32, 24, 32, 16)
        main_layout.setSpacing(10)

        # ── 顶部品牌毛玻璃卡片 + 无边框窗口按钮 ──
        self._header_card = GlassCard(radius=18.0, alpha_top=118, alpha_bottom=84)
        self._header_card.setObjectName("Card")
        self._header_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        header = QHBoxLayout(self._header_card)
        header.setContentsMargins(16, 11, 14, 11)
        header.setSpacing(13)

        header.addWidget(BrandLogoWidget(42))

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_line = QHBoxLayout()
        title_line.setSpacing(8)
        title = QLabel("iOS 极速签发助手")
        title.setObjectName("AppTitle")
        title_line.addWidget(title)
        title_line.addStretch()

        subtitle = QLabel("直连 iPhone 一键安装 · 智能识别首次下签 / 7 天覆盖续签保留应用数据")
        subtitle.setObjectName("AppSubtitle")
        title_col.addLayout(title_line)
        title_col.addWidget(subtitle)
        header.addLayout(title_col, 1)

        win_ctrl = QHBoxLayout()
        win_ctrl.setSpacing(7)
        win_ctrl.setAlignment(Qt.AlignmentFlag.AlignTop)
        min_btn = QPushButton("—")
        min_btn.setObjectName("WinMinBtn")
        min_btn.setFixedSize(30, 30)
        min_btn.setToolTip("最小化")
        min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        min_btn.clicked.connect(self.showMinimized)

        close_btn = QPushButton("×")
        close_btn.setObjectName("WinCloseBtn")
        close_btn.setFixedSize(30, 30)
        close_btn.setToolTip("关闭")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.close)

        win_ctrl.addWidget(min_btn)
        win_ctrl.addWidget(close_btn)
        header.addLayout(win_ctrl)
        main_layout.addWidget(self._header_card)

        # ── 顶部双状态毛玻璃卡片 ──
        pills_row = QHBoxLayout()
        pills_row.setSpacing(13)

        # 设备状态卡
        self._dev_pill = GlassCard(radius=18.0, alpha_top=114, alpha_bottom=80)
        self._dev_pill.setObjectName("StatusPill")
        self._dev_pill.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        dev_l = QHBoxLayout(self._dev_pill)
        dev_l.setContentsMargins(14, 12, 12, 12)
        dev_l.setSpacing(12)

        self._dev_badge = StatusIconBadge("phone", "off")
        dev_l.addWidget(self._dev_badge)

        dev_text_col = QVBoxLayout()
        dev_text_col.setSpacing(2)
        dev_title = QLabel("iPhone 连接状态")
        dev_title.setObjectName("StatusPillTitle")
        self._dev_status_lbl = QLabel("检测中...")
        self._dev_status_lbl.setObjectName("StatusPillValue")
        self._dev_sub_lbl = QLabel("正在读取 USB 通道")
        self._dev_sub_lbl.setObjectName("StatusPillSub")
        self._dev_combo = QComboBox()
        self._dev_combo.setVisible(False)
        self._dev_combo.setMinimumWidth(180)
        self._dev_combo.currentIndexChanged.connect(self._on_selected_device_changed)
        dev_text_col.addWidget(dev_title)
        dev_text_col.addWidget(self._dev_status_lbl)
        dev_text_col.addWidget(self._dev_combo)
        dev_text_col.addWidget(self._dev_sub_lbl)
        dev_l.addLayout(dev_text_col, 1)

        self._start_amds_btn = QPushButton("启动驱动")
        self._start_amds_btn.setObjectName("WarningButton")
        self._start_amds_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_amds_btn.setVisible(False)
        self._start_amds_btn.clicked.connect(self._on_amds_action_clicked)
        dev_l.addWidget(self._start_amds_btn)

        refresh_dev_btn = QPushButton("刷新")
        refresh_dev_btn.setObjectName("PillActionButton")
        refresh_dev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_dev_btn.clicked.connect(self._refresh_devices)
        self._refresh_dev_btn = refresh_dev_btn
        dev_l.addWidget(refresh_dev_btn)

        # Apple ID 状态卡
        self._acc_pill = GlassCard(radius=18.0, alpha_top=114, alpha_bottom=80)
        self._acc_pill.setObjectName("StatusPill")
        self._acc_pill.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        acc_l = QHBoxLayout(self._acc_pill)
        acc_l.setContentsMargins(14, 12, 12, 12)
        acc_l.setSpacing(12)

        self._acc_badge = StatusIconBadge("shield", "off")
        acc_l.addWidget(self._acc_badge)

        acc_text_col = QVBoxLayout()
        acc_text_col.setSpacing(2)
        acc_title = QLabel("Apple ID 签名账号")
        acc_title.setObjectName("StatusPillTitle")
        self._acc_value_lbl = QLabel("未登录")
        self._acc_value_lbl.setObjectName("StatusPillValue")
        self._acc_sub_lbl = QLabel("首次登录后自动保存凭证")
        self._acc_sub_lbl.setObjectName("StatusPillSub")
        acc_sub_row = QHBoxLayout()
        acc_sub_row.setContentsMargins(0, 0, 0, 0)
        acc_sub_row.setSpacing(4)
        self._acc_lock_ico = make_vector_icon_label("lock", "#4338CA", 13)
        self._acc_lock_ico.setVisible(False)
        acc_sub_row.addWidget(self._acc_lock_ico, 0, Qt.AlignmentFlag.AlignVCenter)
        acc_sub_row.addWidget(self._acc_sub_lbl, 1)
        acc_text_col.addWidget(acc_title)
        acc_text_col.addWidget(self._acc_value_lbl)
        acc_text_col.addLayout(acc_sub_row)
        acc_l.addLayout(acc_text_col, 1)

        self._acc_btn = QPushButton("登录账号")
        self._acc_btn.setObjectName("PillActionButton")
        self._acc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._acc_btn.clicked.connect(self._on_account_button)
        acc_l.addWidget(self._acc_btn)

        pills_row.addWidget(self._dev_pill, 1)
        pills_row.addWidget(self._acc_pill, 1)
        main_layout.addLayout(pills_row)

        # ── 核心 IPA 拖拽与信息区（内置可折叠高级选项） ──
        self._drop_card = IpaDropCard()
        self._drop_card.file_selected.connect(self.load_ipa)
        self._drop_card.cleared.connect(self._on_ipa_cleared)
        self._drop_card.custom_id_changed.connect(self._update_bundle_preview)
        self._drop_card.adv_toggled.connect(lambda _v: self._sync_window_height_for_drawer())
        main_layout.addWidget(self._drop_card)

        # ── 主操作按钮与默认折叠的进度抽屉 ──
        action_card = GlassCard(radius=18.0, alpha_top=120, alpha_bottom=86)
        action_card.setObjectName("Card")
        action_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        act_l = QVBoxLayout(action_card)
        act_l.setContentsMargins(18, 14, 18, 14)
        act_l.setSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self._renew_btn = LiquidPrimaryButton(" 请先选择 IPA 安装包")
        self._renew_btn.setIcon(make_action_icon("select_ipa", "#334155", 20))
        self._renew_btn.setIconSize(QSize(20, 20))
        self._renew_btn.setMinimumHeight(50)
        self._renew_btn.setEnabled(False)
        self._renew_btn.clicked.connect(self.start_renewal)

        self._cancel_btn = QPushButton("取消")
        self._cancel_btn.setMinimumHeight(48)
        self._cancel_btn.setVisible(False)
        self._cancel_btn.clicked.connect(self._cancel_renewal)

        btn_row.addWidget(self._renew_btn, 1)
        btn_row.addWidget(self._cancel_btn)
        act_l.addLayout(btn_row)

        # 默认收起的进度条与日志抽屉（点击下签/续签后展开）
        self._progress_drawer = QWidget()
        self._progress_drawer.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._progress_drawer.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        drawer_l = QVBoxLayout(self._progress_drawer)
        drawer_l.setContentsMargins(0, 8, 0, 2)
        drawer_l.setSpacing(10)

        self._step_indicator = ConnectedStepper()
        self._step_indicator.setFixedHeight(52)
        drawer_l.addWidget(self._step_indicator)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFixedHeight(9)
        self._progress_bar.setTextVisible(False)
        drawer_l.addWidget(self._progress_bar)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(2, 0, 2, 0)
        self._progress_lbl = QLabel("")
        self._progress_lbl.setMinimumHeight(24)
        self._progress_lbl.setStyleSheet("font-size: 12px; color: #0F172A; font-weight: 600;")
        self._pct_lbl = QLabel("")
        self._pct_lbl.setMinimumHeight(24)
        self._pct_lbl.setStyleSheet("font-size: 12px; color: #1D4ED8; font-weight: 700;")
        self._copy_log_btn = QPushButton("复制日志")
        self._copy_log_btn.setObjectName("GhostButton")
        self._copy_log_btn.setFixedHeight(26)
        self._copy_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_log_btn.setVisible(False)
        self._copy_log_btn.clicked.connect(self._copy_log)
        self._log_toggle_btn = QPushButton("显示日志 ▾")
        self._log_toggle_btn.setObjectName("GhostButton")
        self._log_toggle_btn.setFixedHeight(26)
        self._log_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._log_toggle_btn.clicked.connect(self._toggle_log)

        status_row.addWidget(self._progress_lbl, 1)
        status_row.addWidget(self._pct_lbl)
        status_row.addWidget(self._copy_log_btn)
        status_row.addWidget(self._log_toggle_btn)
        drawer_l.addLayout(status_row)

        self._log_viewer = QPlainTextEdit()
        self._log_viewer.setObjectName("LogViewer")
        self._log_viewer.setReadOnly(True)
        self._log_viewer.setFixedHeight(124)
        self._log_viewer.setVisible(False)
        drawer_l.addWidget(self._log_viewer)

        self._progress_drawer.setVisible(False)
        act_l.addWidget(self._progress_drawer)

        main_layout.addWidget(action_card)

        # ── 底部最近签发记录（7 天管家）毛玻璃容器 ──
        hist_card = GlassCard(radius=18.0, alpha_top=104, alpha_bottom=74)
        hist_card.setObjectName("Card")
        hist_card_l = QVBoxLayout(hist_card)
        hist_card_l.setContentsMargins(14, 10, 14, 10)
        hist_card_l.setSpacing(8)

        hist_header = QHBoxLayout()
        hist_title = QLabel("最近签发记录（7 天有效期管家）")
        hist_title.setObjectName("SectionTitle")
        self._hist_count_lbl = QLabel("")
        self._hist_count_lbl.setStyleSheet("font-size: 11px; color: #1E293B; font-weight: 600;")
        hist_header.addWidget(hist_title)
        hist_header.addStretch()
        hist_header.addWidget(self._hist_count_lbl)
        hist_card_l.addLayout(hist_header)

        self._hist_scroll = QScrollArea()
        self._hist_scroll.setWidgetResizable(True)
        self._hist_scroll.setMinimumHeight(106)
        self._hist_container = QWidget()
        self._hist_layout = QVBoxLayout(self._hist_container)
        self._hist_layout.setContentsMargins(0, 0, 4, 0)
        self._hist_layout.setSpacing(8)
        self._hist_scroll.setWidget(self._hist_container)
        hist_card_l.addWidget(self._hist_scroll, 1)

        main_layout.addWidget(hist_card, 1)

        # ── 底部折叠式苹果小工具抽屉（默认隐藏，点击下方小图标才展开） ──
        self._toolbox_drawer = AppleToolboxDrawer(
            device_udid_provider=self._selected_device_udid,
            parent=self._root_panel,
        )
        self._toolbox_drawer.collapse_requested.connect(self._collapse_toolbox)
        main_layout.addWidget(self._toolbox_drawer)

        # 底部纯图标工具栏 + 右下角透明缩放手柄
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(2, 2, 0, 0)
        grip_row.setSpacing(8)
        self._toolbox_bar = AppleToolboxBar(self._root_panel)
        self._toolbox_bar.tool_toggled.connect(self._on_toolbox_toggled)
        grip_row.addWidget(self._toolbox_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        grip_row.addStretch()
        size_grip = QSizeGrip(self._root_panel)
        size_grip.setFixedSize(16, 16)
        grip_row.addWidget(size_grip, 0, Qt.AlignmentFlag.AlignBottom)
        main_layout.addLayout(grip_row)

        # 仅给每张顶层毛玻璃卡片垫上真实 DWM Acrylic 模糊垫层（内缩 4px 彻底藏于圆角内），外窗保持纯羽化零边界
        self._underlay_mgr = GlassUnderlayManager(self, self._root_panel, GlassCard, inset_px=4)

    # ── 偏好记忆 ──
    def _auto_restore_last_ipa(self) -> None:
        candidate = str(self._prefs.get("last_ipa_path") or "")
        if not candidate or not Path(candidate).is_file():
            records = load_history()
            if records and Path(records[0].ipa_path).is_file():
                candidate = records[0].ipa_path
        if candidate and Path(candidate).is_file():
            self.load_ipa(candidate, save_pref=False)

    # ── 状态更新 ──
    def _on_poll_tick(self) -> None:
        if (self._worker and self._worker.isRunning()) or (
            self._driver_worker and self._driver_worker.isRunning()
        ):
            return
        self._refresh_devices(silent=True)

    def _refresh_devices(self, silent: bool = False) -> None:
        if self._driver_worker and self._driver_worker.isRunning():
            return
        amds = check_amds_service()
        self._amds_status = amds["status"]

        if self._amds_status == "NOT_INSTALLED":
            self._dev_badge.set_state("off")
            self._dev_status_lbl.setText("未安装 Apple 驱动")
            self._dev_sub_lbl.setText("点右侧“安装驱动”自动部署官方驱动")
            self._dev_status_lbl.setVisible(True)
            self._dev_combo.setVisible(False)
            self._start_amds_btn.setText("安装驱动")
            self._start_amds_btn.setEnabled(True)
            self._start_amds_btn.setVisible(True)
            self._devices = []
        elif self._amds_status == "STOPPED":
            self._dev_badge.set_state("warn")
            self._dev_status_lbl.setText("驱动服务未启动")
            self._dev_sub_lbl.setText("点右侧“启动驱动”开启识别")
            self._dev_status_lbl.setVisible(True)
            self._dev_combo.setVisible(False)
            self._start_amds_btn.setText("启动驱动")
            self._start_amds_btn.setEnabled(True)
            self._start_amds_btn.setVisible(True)
            self._devices = []
        else:
            self._start_amds_btn.setVisible(False)
            devices = list_connected_devices(timeout=0.9, fetch_details=True)
            self._devices = devices
            if not devices:
                self._dev_badge.set_state("warn")
                self._dev_status_lbl.setText("未检测到 iPhone")
                self._dev_sub_lbl.setText("请插紧 USB 并点“信任此电脑”")
                self._dev_status_lbl.setVisible(True)
                self._dev_combo.setVisible(False)
            else:
                self._dev_badge.set_state("ok")
                prev_udid = self._selected_device_udid()
                self._dev_combo.blockSignals(True)
                self._dev_combo.clear()
                select_idx = 0
                for i, d in enumerate(devices):
                    self._dev_combo.addItem(d.display_name, d.udid)
                    if prev_udid and d.udid == prev_udid:
                        select_idx = i
                self._dev_combo.setCurrentIndex(select_idx)
                self._dev_combo.blockSignals(False)

                if len(devices) == 1:
                    dev = devices[0]
                    conn = "USB 直连" if dev.connection_type == "USB" else "Wi-Fi"
                    ver = f" · iOS {dev.product_version}" if dev.product_version else ""
                    self._dev_status_lbl.setText(dev.name or "已连接 iPhone")
                    self._dev_status_lbl.setToolTip(f"UDID: {dev.udid}")
                    self._dev_sub_lbl.setText(f"{conn}{ver} · 已就绪")
                    self._dev_status_lbl.setVisible(True)
                    self._dev_combo.setVisible(False)
                else:
                    self._dev_status_lbl.setVisible(False)
                    self._dev_combo.setVisible(True)
                    self._dev_sub_lbl.setText(f"检测到 {len(devices)} 台设备，请在下拉选择")
        if hasattr(self, "_toolbox_drawer"):
            self._toolbox_drawer.on_connected_device_changed(self._selected_device_udid())

    def _on_selected_device_changed(self) -> None:
        if hasattr(self, "_toolbox_drawer"):
            self._toolbox_drawer.on_connected_device_changed(self._selected_device_udid())

    def _on_toolbox_toggled(self, tool_key: str) -> None:
        if not tool_key:
            self._collapse_toolbox()
            return
        if not self._toolbox_drawer.isVisible():
            self._compact_height_before_toolbox = self.height()
        self._toolbox_drawer.show_tool(tool_key)
        self._sync_window_height_for_drawer()

    def _collapse_toolbox(self) -> None:
        self._toolbox_bar.clear_active()
        if not self._toolbox_drawer.isVisible():
            return
        self._toolbox_drawer.show_tool("")
        if self._compact_height_before_toolbox is not None and not self._progress_drawer.isVisible():
            target_h = max(self.minimumHeight(), self._compact_height_before_toolbox)
            self._compact_height_before_toolbox = None
            self.centralWidget().layout().activate()
            min_needed = self.centralWidget().layout().totalMinimumSize().height()
            self.resize(self.width(), max(target_h, min_needed))
        self._underlay_mgr.schedule_sync()

    def _selected_device_udid(self) -> Optional[str]:
        if not self._devices:
            return None
        if len(self._devices) == 1:
            return self._devices[0].udid
        data = self._dev_combo.currentData()
        return str(data) if data else self._devices[0].udid

    def _on_amds_action_clicked(self) -> None:
        if self._amds_status == "NOT_INSTALLED":
            self._install_apple_driver()
        else:
            self._on_start_amds()

    def _install_apple_driver(self) -> None:
        if self._driver_worker and self._driver_worker.isRunning():
            return
        self._dev_badge.set_state("warn")
        self._dev_status_lbl.setText("正在部署 Apple 驱动")
        self._dev_sub_lbl.setText("正在连接 Apple 官方服务器...")
        self._dev_status_lbl.setVisible(True)
        self._dev_combo.setVisible(False)
        self._start_amds_btn.setText("安装中...")
        self._start_amds_btn.setEnabled(False)
        self._start_amds_btn.setVisible(True)
        self._refresh_dev_btn.setEnabled(False)

        self._driver_worker = DriverInstallWorker(parent=self)
        self._driver_worker.progress_signal.connect(self._on_driver_install_progress)
        self._driver_worker.finished_signal.connect(self._on_driver_install_finished)
        self._driver_worker.start()

    def _on_driver_install_progress(self, text: str) -> None:
        self._dev_sub_lbl.setText(text)

    def _on_driver_install_finished(self, ok: bool, message: str) -> None:
        worker = self._driver_worker
        self._driver_worker = None
        if worker is not None:
            worker.wait(1000)
            worker.deleteLater()
        self._start_amds_btn.setEnabled(True)
        self._refresh_dev_btn.setEnabled(True)
        self._refresh_devices()
        if not ok and self._amds_status != "RUNNING":
            QMessageBox.warning(self, "驱动安装未完成", message)

    def _on_start_amds(self) -> None:
        self._start_amds_btn.setEnabled(False)
        self._start_amds_btn.setText("启动中...")
        ok = start_amds_service_elevated()
        self._start_amds_btn.setEnabled(True)
        self._start_amds_btn.setText("启动驱动")
        self._refresh_devices()
        if not ok and self._amds_status != "RUNNING":
            QMessageBox.warning(
                self,
                "启动失败",
                "未能启动 Apple Mobile Device Service。\n请在弹出的 UAC 权限窗口点击“是”，或手动在“服务(services.msc)”中启动它。",
            )

    def _refresh_account_ui(self) -> None:
        self._account_state = load_account_state()
        if self._account_state.is_logged_in and self._account_state.selected_account:
            acc = self._account_state.selected_account
            self._acc_badge.set_state("ok")
            self._acc_value_lbl.setText(format_account_display(acc.email))
            self._acc_value_lbl.setToolTip(f"{acc.email} (Team: {acc.team_id or '个人团队'})")
            if acc.has_saved_password:
                self._acc_lock_ico.setVisible(True)
                self._acc_sub_lbl.setText(f"已记凭证 · Team {acc.team_id or '-'}")
            else:
                self._acc_lock_ico.setVisible(False)
                self._acc_sub_lbl.setText(f"会话有效 · Team {acc.team_id or '-'}")
            self._acc_btn.setText("账号管理")
        else:
            self._acc_badge.set_state("off")
            self._acc_lock_ico.setVisible(False)
            self._acc_value_lbl.setText("未登录 Apple ID")
            self._acc_sub_lbl.setText("登录后自动保存凭证免重复输入")
            self._acc_btn.setText("登录账号")
        self._refresh_sign_action_labels()

    def _on_account_button(self) -> None:
        if self._account_state.is_logged_in:
            dlg = AccountManageDialog(self._account_state, self)
            dlg.account_changed.connect(self._refresh_account_ui)
            dlg.exec()
        else:
            dlg = AppleLoginDialog(parent=self)
            if dlg.exec() == dlg.DialogCode.Accepted:
                self._refresh_account_ui()

    def _refresh_history_ui(self) -> None:
        while self._hist_layout.count():
            item = self._hist_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        records = load_history()
        self._hist_count_lbl.setText(f"共 {len(records)} 个应用" if records else "")

        if records and Path(records[0].ipa_path).is_file():
            self._drop_card.set_recent_quick_load(records[0].app_name, records[0].ipa_path)
        else:
            self._drop_card.set_recent_quick_load("", "")

        if not records:
            empty = QLabel("暂无签发记录。完成一次下签/续签后，这里会自动显示 7 天倒计时并支持一键续签。")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #1E293B; font-size: 12px; padding: 22px 0;")
            self._hist_layout.addWidget(empty)
            self._hist_layout.addStretch()
            self._refresh_sign_action_labels()
            return

        for rec in records:
            row = HistoryRowWidget(rec)
            row.renew_clicked.connect(self._on_history_renew)
            row.load_clicked.connect(self._on_history_load)
            row.delete_clicked.connect(self._on_history_delete)
            self._hist_layout.addWidget(row)
        self._hist_layout.addStretch()
        self._refresh_sign_action_labels()

    # ── 智能识别首次下签 / 续签 ──
    def _is_current_ipa_renewal(self) -> bool:
        if not self._current_ipa:
            return False
        acc = self._account_state.selected_account
        return has_signing_history(
            orig_bundle_id=self._current_ipa.bundle_id,
            ipa_path=self._current_ipa.ipa_path,
            account_email=acc.email if acc else None,
            team_id=acc.team_id if acc else None,
            embedded_team_id=self._current_ipa.embedded_team_id,
        )

    def _refresh_sign_action_labels(self) -> None:
        if not self._current_ipa:
            self._renew_btn.setIcon(make_action_icon("select_ipa", "#334155", 20))
            self._renew_btn.setText(" 请先选择 IPA 安装包")
            return
        is_renewal = self._is_current_ipa_renewal()
        if is_renewal:
            self._renew_btn.setIcon(make_action_icon("renew", "#FFFFFF", 20))
            self._renew_btn.setText(" 确认一键续签")
        else:
            self._renew_btn.setIcon(make_action_icon("first_sign", "#FFFFFF", 20))
            self._renew_btn.setText(" 确认一键下签")
        self._drop_card.update_target_bundle_display(
            self._current_ipa.bundle_id,
            self._compute_target_bundle_id(),
            True,
            is_renewal=is_renewal,
        )

    # ── IPA 加载与选项 ──
    def load_ipa(self, ipa_path: str, save_pref: bool = True) -> bool:
        try:
            info = parse_ipa(ipa_path)
        except Exception as exc:
            QMessageBox.warning(self, "IPA 解析失败", str(exc))
            return False

        self._current_ipa = info
        if save_pref:
            save_ui_prefs(last_ipa_path=info.ipa_path)

        is_renewal = self._is_current_ipa_renewal()
        target_id = self._compute_target_bundle_id()
        self._drop_card.set_ipa_info(info, target_id, True, is_renewal=is_renewal)
        self._renew_btn.setEnabled(True)
        self._refresh_sign_action_labels()

        # 未点击签发前保持进度抽屉收起
        if not (self._worker and self._worker.isRunning()):
            self._progress_drawer.setVisible(False)
            self._step_indicator.reset()
            self._progress_bar.setValue(0)
            self._pct_lbl.setText("")
            self._progress_lbl.setStyleSheet("font-size: 12px; color: #0F172A; font-weight: 600;")
            action_word = "续签" if is_renewal else "下签"
            self._progress_lbl.setText(f"已就绪：{info.app_name}（点击上方“确认一键{action_word}”开始）")

        if info.warnings:
            self._append_log("提示：" + "；".join(info.warnings))
        self._underlay_mgr.schedule_sync()
        return True

    def _on_ipa_cleared(self) -> None:
        self._current_ipa = None
        save_ui_prefs(last_ipa_path="")
        self._renew_btn.setEnabled(False)
        self._refresh_sign_action_labels()
        self._progress_drawer.setVisible(False)
        self._step_indicator.reset()
        self._progress_bar.setValue(0)
        self._pct_lbl.setText("")
        self._progress_lbl.setText("")
        self._underlay_mgr.schedule_sync()

    def _compute_target_bundle_id(self) -> str:
        if not self._current_ipa:
            return ""
        acc = self._account_state.selected_account
        return resolve_target_bundle_id(
            orig_bundle_id=self._current_ipa.bundle_id,
            account_email=acc.email if acc else None,
            team_id=acc.team_id if acc else None,
            custom_override=self._drop_card.custom_bundle_id() or None,
        )

    def _update_bundle_preview(self) -> None:
        if not self._current_ipa:
            return
        self._drop_card.update_target_bundle_display(
            self._current_ipa.bundle_id,
            self._compute_target_bundle_id(),
            True,
            is_renewal=self._is_current_ipa_renewal(),
        )

    def _sync_window_height_for_drawer(self) -> None:
        self._progress_drawer.updateGeometry()
        self.centralWidget().layout().activate()
        needed_h = self.centralWidget().layout().totalMinimumSize().height()
        if needed_h > self.height():
            self.resize(self.width(), needed_h + 6)
        self._underlay_mgr.schedule_sync()

    def _toggle_log(self) -> None:
        vis = not self._log_viewer.isVisible()
        self._log_viewer.setVisible(vis)
        self._copy_log_btn.setVisible(vis)
        self._log_toggle_btn.setText("隐藏日志 ▴" if vis else "显示日志 ▾")
        self._sync_window_height_for_drawer()

    def _copy_log(self) -> None:
        QApplication.clipboard().setText(self._log_viewer.toPlainText())
        self._copy_log_btn.setText("已复制 ✓")
        QTimer.singleShot(1400, lambda: self._copy_log_btn.setText("复制日志"))

    def _append_log(self, text: str) -> None:
        self._log_viewer.appendPlainText(text)
        sb = self._log_viewer.verticalScrollBar()
        sb.setValue(sb.maximum())

    # ── 历史记录操作 ──
    def _pick_record_ipa(self, record: RenewRecord) -> Optional[str]:
        if Path(record.ipa_path).is_file():
            return record.ipa_path
        new_path, _ = QFileDialog.getOpenFileName(
            self,
            f"原 IPA 已移动，请重新选择 {record.app_name} 的 .ipa 文件",
            "",
            "iOS 应用安装包 (*.ipa)",
        )
        return new_path or None

    def _on_history_load(self, record: RenewRecord) -> None:
        ipa_path = self._pick_record_ipa(record)
        if not ipa_path:
            return
        self._drop_card.reset_custom_fields()
        self.load_ipa(ipa_path)

    def _on_history_renew(self, record: RenewRecord) -> None:
        ipa_path = self._pick_record_ipa(record)
        if not ipa_path:
            return
        self._drop_card.reset_custom_fields()
        if self.load_ipa(ipa_path):
            self.start_renewal()

    def _on_history_delete(self, record: RenewRecord) -> None:
        ret = QMessageBox.question(
            self,
            "移除记录",
            f"确定移除「{record.app_name}」的续签记录吗？（不会卸载手机上的应用）",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        remove_history_record(record.orig_bundle_id, record.account_email)
        self._refresh_history_ui()

    # ── 一键续签流程 ──
    def start_renewal(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        if not self._current_ipa:
            QMessageBox.information(self, "提示", "请先选择或拖入要续签的 .ipa 文件。")
            return

        # 未登录则自动弹出登录向导，登录成功无缝继续
        self._account_state = load_account_state()
        if not self._account_state.is_logged_in:
            dlg = AppleLoginDialog(parent=self)
            if dlg.exec() == dlg.DialogCode.Accepted:
                self._refresh_account_ui()
                if not self._account_state.is_logged_in:
                    return
            else:
                return

        install_mode = True
        self._refresh_devices()
        if self._amds_status == "NOT_INSTALLED":
            ret = QMessageBox.question(
                self,
                "缺少 Apple 驱动",
                "未检测到 Apple Mobile Device Service 驱动，无法识别 iPhone。\n\n"
                "是否立即自动下载并安装 Apple 官方独立驱动（无需安装完整 iTunes）？",
            )
            if ret == QMessageBox.StandardButton.Yes:
                self._install_apple_driver()
            return
        if self._amds_status == "STOPPED":
            ret = QMessageBox.question(
                self,
                "驱动服务未启动",
                "Apple Mobile Device Service 当前已停止，无法识别 iPhone。\n是否立即提权启动该服务？",
            )
            if ret == QMessageBox.StandardButton.Yes:
                self._on_start_amds()
            if self._amds_status != "RUNNING":
                return
        device_udid = self._selected_device_udid()
        if not device_udid:
            QMessageBox.warning(
                self,
                "未检测到 iPhone",
                "请用 USB 数据线连接 iPhone，解锁手机屏幕并点击“信任此电脑”，然后重试。",
            )
            return

        export_path: Optional[str] = None
        is_renewal = self._is_current_ipa_renewal()
        action_word = "续签" if is_renewal else "下签"
        target_bundle_id = self._compute_target_bundle_id()
        custom_name = self._drop_card.custom_app_name() or None

        self._active_task_is_renewal = is_renewal
        self._renew_btn.setEnabled(False)
        self._cancel_btn.setVisible(True)
        self._progress_drawer.setVisible(True)
        self._log_viewer.clear()
        self._step_indicator.set_stage(0)
        self._progress_bar.setValue(6)
        self._pct_lbl.setText("6%")
        self._progress_lbl.setStyleSheet("font-size: 12px; color: #1D4ED8; font-weight: 600;")
        self._progress_lbl.setText(f"准备开始{action_word}...")
        self._sync_window_height_for_drawer()

        self._worker = RenewWorker(
            ipa_path=self._current_ipa.ipa_path,
            install_to_device=install_mode,
            device_udid=device_udid,
            export_ipa_path=export_path,
            target_bundle_id=target_bundle_id,
            custom_name=custom_name,
            parent=self,
        )
        self._worker.progress_signal.connect(self._on_renew_progress)
        self._worker.log_signal.connect(self._append_log)
        self._worker.need_2fa_signal.connect(self._on_worker_need_2fa)
        self._worker.finished_signal.connect(
            lambda ok, msg, out_path: self._on_renew_finished(
                ok, msg, out_path, install_mode, target_bundle_id
            )
        )
        self._worker.start()

    def _on_worker_need_2fa(self, prompt: str, can_sms: bool) -> None:
        if not self._worker:
            return
        dlg = Quick2FADialog(prompt=prompt, can_sms=can_sms, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted and dlg.submitted_value:
            self._worker.submit_2fa_code(dlg.submitted_value)
        else:
            self._worker.cancel()

    def _cancel_renewal(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._cancel_btn.setEnabled(False)

    def _on_renew_progress(self, stage_idx: int, percent: int, status_text: str) -> None:
        p = max(0, min(100, percent))
        self._step_indicator.set_stage(stage_idx, finished=(p >= 100))
        self._progress_bar.setValue(p)
        self._pct_lbl.setText(f"{p}%")
        self._progress_lbl.setText(status_text)

    def _on_renew_finished(
        self,
        ok: bool,
        message: str,
        exported_path: str,
        install_mode: bool,
        signed_bundle_id: str,
    ) -> None:
        self._renew_btn.setEnabled(self._current_ipa is not None)
        self._cancel_btn.setVisible(False)
        self._cancel_btn.setEnabled(True)
        self._refresh_account_ui()

        action_word = "续签" if self._active_task_is_renewal else "下签"
        if ok:
            self._step_indicator.set_stage(3, finished=True)
            self._progress_bar.setValue(100)
            self._pct_lbl.setText("100%")
            self._progress_lbl.setStyleSheet("font-size: 12px; color: #047857; font-weight: 700;")
            self._progress_lbl.setText(message)

            if self._current_ipa and self._account_state.selected_account:
                acc = self._account_state.selected_account
                mode_key = "both" if (install_mode and exported_path) else ("install" if install_mode else "export")
                record_renewal(
                    ipa_path=self._current_ipa.ipa_path,
                    app_name=self._current_ipa.app_name,
                    version=self._current_ipa.version,
                    orig_bundle_id=self._current_ipa.bundle_id,
                    signed_bundle_id=signed_bundle_id or self._current_ipa.bundle_id,
                    account_email=acc.email,
                    team_id=acc.team_id,
                    icon_png_bytes=self._current_ipa.icon_png_bytes,
                    mode=mode_key,
                )
                self._refresh_history_ui()

            QMessageBox.information(self, f"{action_word}成功", message)
        else:
            self._progress_lbl.setStyleSheet("font-size: 12px; color: #B91C1C; font-weight: 600;")
            self._progress_lbl.setText(message.splitlines()[0])
            if not self._log_viewer.isVisible():
                self._toggle_log()
            QMessageBox.warning(self, f"{action_word}未完成", message)

    def closeEvent(self, event) -> None:
        if self._worker and self._worker.isRunning():
            ret = QMessageBox.question(
                self,
                "任务进行中",
                "当前正在执行签名/安装任务，确定要中止并退出吗？",
            )
            if ret != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._worker.cancel()
            self._worker.wait(2000)
        if self._driver_worker and self._driver_worker.isRunning():
            ret = QMessageBox.question(
                self,
                "驱动安装中",
                "当前正在自动下载并安装 Apple 官方驱动，确定要中止并退出吗？",
            )
            if ret != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._driver_worker.cancel()
            self._driver_worker.wait(2000)
        if hasattr(self, "_toolbox_drawer"):
            self._toolbox_drawer.shutdown_workers()
        super().closeEvent(event)
