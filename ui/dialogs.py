"""Apple ID 登录对话框（DPAPI 自动记住凭证 + 历史账号下拉）、快捷 2FA 接力弹窗与账号管理对话框。"""

from __future__ import annotations

import re
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.account_store import (
    AccountState,
    clear_saved_password,
    get_saved_password,
    load_account_state,
)
from core.signer_engine import AccountLoginWorker, logout_account, switch_account
from ui.widgets import GlassCard, RootGlassPanel, make_vector_icon_label
from ui.win_glass import GlassUnderlayManager


def normalize_apple_id(raw: str) -> Optional[str]:
    """规范化 Apple ID：支持邮箱或手机号（中国大陆手机号自动补齐 86 前缀，不含 + 与空格）。"""
    text = (raw or "").strip()
    if not text:
        return None
    if "@" in text:
        parts = text.split("@", 1)
        if parts[0].strip() and parts[1].strip():
            return text
        return None
    cleaned = re.sub(r"[\s\-()]", "", text)
    m_cn = re.match(r"^(?:\+?86|0086)?(1[3-9]\d{9})$", cleaned)
    if m_cn:
        return f"86{m_cn.group(1)}"
    m_intl = re.match(r"^\+?(\d{7,15})$", cleaned)
    if m_intl:
        return m_intl.group(1)
    return None


def format_account_display(email: str) -> str:
    """将 8613800138000 友好展示为 +86 138****8000，邮箱保持清晰原样。"""
    text = (email or "").strip()
    if re.fullmatch(r"861[3-9]\d{9}", text):
        return f"+86 {text[2:5]}****{text[-4:]}"
    return text


class GlassDialog(QDialog):
    """边缘羽化半透明毛玻璃无边框对话框基类（支持拖动与自动居中）。"""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._glass_applied = False
        self._centered_once = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._glass_root = RootGlassPanel(radius=22.0, feather=36, fill_alpha=102, parent=self)
        outer.addWidget(self._glass_root)

        self._root_layout = QVBoxLayout(self._glass_root)
        self._root_layout.setContentsMargins(28, 24, 28, 24)
        self._root_layout.setSpacing(11)

        self._underlay_mgr = GlassUnderlayManager(self, self._glass_root, GlassCard, inset_px=4)

    def _add_glass_header(self, title_text: str, subtitle_text: str = "") -> GlassCard:
        hdr_card = GlassCard(radius=16.0, alpha_top=118, alpha_bottom=84)
        hdr_card.setObjectName("Card")
        hdr_l = QHBoxLayout(hdr_card)
        hdr_l.setContentsMargins(16, 12, 12, 12)
        hdr_l.setSpacing(10)

        col = QVBoxLayout()
        col.setSpacing(3)
        title = QLabel(title_text)
        title.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A;")
        col.addWidget(title)
        if subtitle_text:
            sub = QLabel(subtitle_text)
            sub.setWordWrap(True)
            sub.setStyleSheet("font-size: 12px; color: #1E293B;")
            col.addWidget(sub)
        hdr_l.addLayout(col, 1)

        close_btn = QPushButton("×")
        close_btn.setObjectName("WinCloseBtn")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip("关闭")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        hdr_l.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._root_layout.addWidget(hdr_card)
        return hdr_card

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._centered_once:
            self._centered_once = True
            parent = self.parentWidget()
            if parent is not None and parent.isVisible():
                target = parent.frameGeometry().center() - self.rect().center()
                self.move(target)
        self._underlay_mgr.sync()
        QTimer.singleShot(30, self._underlay_mgr.sync)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if not isinstance(child, (QPushButton, QLineEdit, QComboBox, QCheckBox, QPlainTextEdit)):
                wh = self.windowHandle()
                if wh is not None:
                    wh.startSystemMove()
                    event.accept()
                    return
        super().mousePressEvent(event)


class Quick2FADialog(GlassDialog):
    """后台静默刷新会话时按需弹出的极简 6 位验证码毛玻璃窗口（免重填账号密码）。"""

    def __init__(self, prompt: str, can_sms: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("双重认证 (2FA)")
        self.setFixedWidth(444)
        self.submitted_value: Optional[str] = None

        self._add_glass_header(
            "输入 6 位双重认证验证码",
            prompt or "Apple 要求验证身份，请输入受信任设备或短信收到的 6 位验证码：",
        )

        body_card = GlassCard(radius=17.0, alpha_top=120, alpha_bottom=86)
        body_card.setObjectName("Card")
        layout = QVBoxLayout(body_card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        self._code_edit = QLineEdit()
        self._code_edit.setPlaceholderText("• • • • • •")
        self._code_edit.setMaxLength(8)
        self._code_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._code_edit.setStyleSheet(
            "font-size: 20px; font-weight: 700; letter-spacing: 6px; padding: 10px;"
        )
        self._code_edit.returnPressed.connect(self._on_submit)

        btn_row = QHBoxLayout()
        if can_sms:
            sms_btn = QPushButton("改发短信")
            sms_btn.clicked.connect(self._on_sms)
            btn_row.addWidget(sms_btn)
        btn_row.addStretch()

        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)

        ok_btn = QPushButton("提交验证")
        ok_btn.setObjectName("PrimaryButton")
        ok_btn.setStyleSheet("padding: 8px 18px; font-size: 13px; border-radius: 9px;")
        ok_btn.clicked.connect(self._on_submit)

        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)

        layout.addWidget(self._code_edit)
        layout.addLayout(btn_row)
        self._root_layout.addWidget(body_card)
        self._code_edit.setFocus()

    def _on_submit(self) -> None:
        code = self._code_edit.text().strip()
        if not code:
            return
        self.submitted_value = code
        self.accept()

    def _on_sms(self) -> None:
        self.submitted_value = "sms"
        self.accept()


class AppleLoginDialog(GlassDialog):
    """绑定/登录 Apple ID 毛玻璃对话框：支持历史账号下拉、DPAPI 加密记住密码与 2FA。"""

    login_succeeded = Signal(str)

    def __init__(self, prefill_email: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("登录 Apple ID")
        self.setFixedWidth(500)

        self._worker: Optional[AccountLoginWorker] = None
        self._waiting_2fa = False
        self._acc_state = load_account_state()

        self._add_glass_header(
            "登录 Apple ID",
            "支持邮箱或中国大陆手机号登录。勾选“自动记住登录凭证”后，后续会话过期将自动免密刷新。",
        )

        form_card = GlassCard(radius=17.0, alpha_top=120, alpha_bottom=86)
        form_card.setObjectName("Card")
        layout = QVBoxLayout(form_card)
        layout.setContentsMargins(18, 15, 18, 15)
        layout.setSpacing(10)

        # 账号可编辑下拉框（记忆历史账号）
        layout.addWidget(QLabel("Apple ID（邮箱或手机号）"))
        self._account_combo = QComboBox()
        self._account_combo.setEditable(True)
        self._account_combo.lineEdit().setPlaceholderText("邮箱，或直接输入 11 位手机号")
        for acc in self._acc_state.accounts:
            self._account_combo.addItem(acc.email)
        if prefill_email:
            self._account_combo.setEditText(prefill_email)
        elif self._acc_state.selected_email:
            self._account_combo.setEditText(self._acc_state.selected_email)
        self._account_combo.currentTextChanged.connect(self._on_account_text_changed)
        layout.addWidget(self._account_combo)

        # 密码框 + 显示/隐藏按钮
        layout.addWidget(QLabel("密码"))
        pwd_row = QHBoxLayout()
        pwd_row.setSpacing(8)
        self._pwd_edit = QLineEdit()
        self._pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._pwd_edit.setPlaceholderText("输入 Apple ID 密码")
        self._eye_btn = QPushButton("显示")
        self._eye_btn.setFixedWidth(56)
        self._eye_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._eye_btn.clicked.connect(self._toggle_password_echo)
        pwd_row.addWidget(self._pwd_edit, 1)
        pwd_row.addWidget(self._eye_btn)
        layout.addLayout(pwd_row)

        self._autofill_hint = QWidget()
        self._autofill_hint.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        af_l = QHBoxLayout(self._autofill_hint)
        af_l.setContentsMargins(0, 0, 0, 0)
        af_l.setSpacing(5)
        af_ico = make_vector_icon_label("lock", "#4338CA", 13)
        af_txt = QLabel("已自动填入本机 DPAPI 加密保存的密码")
        af_txt.setStyleSheet("font-size: 11px; color: #4338CA; font-weight: 600;")
        af_l.addWidget(af_ico, 0, Qt.AlignmentFlag.AlignVCenter)
        af_l.addWidget(af_txt, 1)
        self._autofill_hint.setVisible(False)
        layout.addWidget(self._autofill_hint)

        # 自动记住登录凭证选项（默认勾选）
        self._remember_chk = QCheckBox("自动记住登录凭证（Windows DPAPI 本机加密，仅当前账户可读）")
        self._remember_chk.setChecked(True)
        layout.addWidget(self._remember_chk)

        # 2FA 区域（按需显现）
        self._tfa_frame = QFrame()
        self._tfa_frame.setObjectName("TfaFrame")
        tfa_layout = QVBoxLayout(self._tfa_frame)
        tfa_layout.setContentsMargins(12, 10, 12, 10)
        tfa_layout.setSpacing(8)

        self._tfa_hint = QLabel("请输入受信任设备上弹出的 6 位验证码：")
        self._tfa_hint.setWordWrap(True)
        self._tfa_hint.setStyleSheet("font-size: 12px; color: #1E3A8A; font-weight: 600;")

        tfa_row = QHBoxLayout()
        self._tfa_edit = QLineEdit()
        self._tfa_edit.setPlaceholderText("6 位验证码")
        self._tfa_edit.setMaxLength(8)
        self._tfa_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tfa_edit.setStyleSheet("font-size: 15px; font-weight: 700; letter-spacing: 3px;")
        self._sms_btn = QPushButton("改发短信")
        self._sms_btn.setVisible(False)
        self._sms_btn.clicked.connect(self._send_sms_request)
        self._tfa_submit_btn = QPushButton("提交验证码")
        self._tfa_submit_btn.setObjectName("PrimaryButton")
        self._tfa_submit_btn.setStyleSheet("padding: 7px 14px; font-size: 13px; border-radius: 8px;")
        self._tfa_submit_btn.clicked.connect(self._submit_2fa)
        tfa_row.addWidget(self._tfa_edit, 1)
        tfa_row.addWidget(self._sms_btn)
        tfa_row.addWidget(self._tfa_submit_btn)

        tfa_layout.addWidget(self._tfa_hint)
        tfa_layout.addLayout(tfa_row)
        self._tfa_frame.setVisible(False)
        layout.addWidget(self._tfa_frame)

        # 状态提示与折叠日志
        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet("font-size: 12px; color: #1E293B;")
        layout.addWidget(self._status_lbl)

        self._log_box = QPlainTextEdit()
        self._log_box.setObjectName("LogViewer")
        self._log_box.setReadOnly(True)
        self._log_box.setFixedHeight(98)
        self._log_box.setVisible(False)
        layout.addWidget(self._log_box)

        # 底部按钮
        btn_row = QHBoxLayout()
        self._toggle_log_btn = QPushButton("查看日志")
        self._toggle_log_btn.setObjectName("GhostButton")
        self._toggle_log_btn.clicked.connect(self._toggle_log)

        self._cancel_btn = QPushButton("取消")
        self._cancel_btn.clicked.connect(self.reject)

        self._login_btn = QPushButton("登录并保存凭证")
        self._login_btn.setObjectName("PrimaryButton")
        self._login_btn.setStyleSheet("padding: 8px 18px; font-size: 13px; border-radius: 9px;")
        self._login_btn.clicked.connect(self._start_login)

        btn_row.addWidget(self._toggle_log_btn)
        btn_row.addStretch()
        btn_row.addWidget(self._cancel_btn)
        btn_row.addWidget(self._login_btn)
        layout.addLayout(btn_row)

        self._root_layout.addWidget(form_card)

        self._pwd_edit.returnPressed.connect(self._start_login)
        self._tfa_edit.returnPressed.connect(self._submit_2fa)

        # 初始尝试自动回填已保存的加密密码
        self._try_autofill_password(self._account_combo.currentText())

    def _toggle_password_echo(self) -> None:
        if self._pwd_edit.echoMode() == QLineEdit.EchoMode.Password:
            self._pwd_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self._eye_btn.setText("隐藏")
        else:
            self._pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self._eye_btn.setText("显示")

    def _on_account_text_changed(self, text: str) -> None:
        self._try_autofill_password(text)

    def _try_autofill_password(self, raw_account: str) -> None:
        normalized = normalize_apple_id(raw_account) or raw_account.strip()
        saved = get_saved_password(normalized) if normalized else None
        if saved:
            self._pwd_edit.setText(saved)
            self._autofill_hint.setVisible(True)
        else:
            self._autofill_hint.setVisible(False)

    def _toggle_log(self) -> None:
        visible = not self._log_box.isVisible()
        self._log_box.setVisible(visible)
        self._toggle_log_btn.setText("隐藏日志" if visible else "查看日志")
        self.adjustSize()
        self._underlay_mgr.schedule_sync()

    def _start_login(self) -> None:
        normalized = normalize_apple_id(self._account_combo.currentText())
        pwd = self._pwd_edit.text()
        if not normalized:
            QMessageBox.warning(self, "提示", "请输入有效的 Apple ID 邮箱或手机号。")
            return
        if not pwd:
            QMessageBox.warning(self, "提示", "请输入 Apple ID 密码。")
            return
        self._account_combo.setEditText(normalized)
        email = normalized

        self._account_combo.setEnabled(False)
        self._pwd_edit.setEnabled(False)
        self._remember_chk.setEnabled(False)
        self._login_btn.setEnabled(False)
        self._tfa_frame.setVisible(False)
        self._status_lbl.setStyleSheet("font-size: 12px; color: #1D4ED8; font-weight: 600;")
        self._status_lbl.setText("正在连接 Apple 认证服务器，请稍候...")
        self._log_box.clear()

        self._worker = AccountLoginWorker(
            email,
            pwd,
            remember_password=self._remember_chk.isChecked(),
            parent=self,
        )
        self._worker.log_signal.connect(self._append_log)
        self._worker.need_2fa_signal.connect(self._on_need_2fa)
        self._worker.finished_signal.connect(self._on_finished)
        self._worker.start()

    def _append_log(self, line: str) -> None:
        self._log_box.appendPlainText(line)

    def _on_need_2fa(self, prompt: str, can_sms: bool) -> None:
        self._waiting_2fa = True
        self._tfa_hint.setText(prompt or "请输入受信任苹果设备上弹出的 6 位验证码：")
        self._sms_btn.setVisible(can_sms)
        self._tfa_edit.clear()
        self._tfa_frame.setVisible(True)
        self._tfa_edit.setFocus()
        self._status_lbl.setText("等待输入双重认证验证码...")
        self.adjustSize()
        self._underlay_mgr.schedule_sync()

    def _submit_2fa(self) -> None:
        if not self._worker or not self._waiting_2fa:
            return
        code = self._tfa_edit.text().strip()
        if not code:
            return
        self._waiting_2fa = False
        self._tfa_frame.setVisible(False)
        self._status_lbl.setText("正在校验 6 位验证码...")
        self._worker.submit_2fa_code(code)

    def _send_sms_request(self) -> None:
        if not self._worker or not self._waiting_2fa:
            return
        self._waiting_2fa = False
        self._tfa_frame.setVisible(False)
        self._status_lbl.setText("正在请求发送短信验证码...")
        self._worker.submit_2fa_code("sms")

    def _on_finished(self, ok: bool, message: str) -> None:
        self._account_combo.setEnabled(True)
        self._pwd_edit.setEnabled(True)
        self._remember_chk.setEnabled(True)
        self._login_btn.setEnabled(True)
        self._tfa_frame.setVisible(False)
        self._waiting_2fa = False

        if ok:
            email = self._account_combo.currentText().strip()
            self.login_succeeded.emit(email)
            self.accept()
        else:
            self._status_lbl.setStyleSheet("font-size: 12px; color: #B91C1C; font-weight: 600;")
            self._status_lbl.setText(message)
            if not self._log_box.isVisible():
                self._toggle_log()

    def reject(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1500)
        super().reject()


class AccountManageDialog(GlassDialog):
    """已保存 Apple ID 切换、记住/清除加密凭证与退出管理的半透明毛玻璃对话框。"""

    account_changed = Signal()

    def __init__(self, state: AccountState, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Apple ID 账号与凭证管理")
        self.setFixedWidth(556)
        self._state = state

        self._add_glass_header(
            "Apple ID 账号与登录凭证",
            "保存的密码通过 Windows DPAPI 绑定当前系统账户加密存储，磁盘无明文。",
        )

        if not state.accounts:
            empty_card = GlassCard(radius=16.0, alpha_top=116, alpha_bottom=84)
            empty_card.setObjectName("Card")
            el = QVBoxLayout(empty_card)
            el.setContentsMargins(16, 18, 16, 18)
            empty = QLabel("当前还没有绑定任何 Apple ID。")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #1E293B; font-size: 13px;")
            el.addWidget(empty)
            self._root_layout.addWidget(empty_card)
        else:
            for acc in state.accounts:
                card = GlassCard(radius=16.0, alpha_top=118, alpha_bottom=84, hover_enabled=True)
                card.setObjectName("Card")
                card_l = QVBoxLayout(card)
                card_l.setContentsMargins(14, 12, 14, 12)
                card_l.setSpacing(8)

                top_row = QHBoxLayout()
                info_col = QVBoxLayout()
                info_col.setSpacing(3)
                email_lbl = QLabel(format_account_display(acc.email))
                email_lbl.setToolTip(acc.email)
                email_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")

                meta_parts = [f"Team: {acc.team_id or '个人团队'}"]
                if acc.first_name:
                    meta_parts.insert(0, acc.first_name)
                meta_lbl = QLabel("  ·  ".join(meta_parts))
                meta_lbl.setStyleSheet("font-size: 11px; color: #1E293B;")
                info_col.addWidget(email_lbl)
                info_col.addWidget(meta_lbl)
                top_row.addLayout(info_col, 1)

                if acc.is_selected:
                    tag = QLabel("当前使用")
                    tag.setObjectName("BadgeOk")
                    top_row.addWidget(tag)
                else:
                    use_btn = QPushButton("切换使用")
                    use_btn.clicked.connect(lambda _=False, e=acc.email: self._switch_to(e))
                    top_row.addWidget(use_btn)

                card_l.addLayout(top_row)

                # 第二行：凭证状态徽章与快捷操作
                cred_row = QHBoxLayout()
                cred_row.setSpacing(8)
                if acc.has_saved_password:
                    cred_tag = QFrame()
                    cred_tag.setObjectName("BadgeSaved")
                    ct_l = QHBoxLayout(cred_tag)
                    ct_l.setContentsMargins(8, 2, 8, 2)
                    ct_l.setSpacing(5)
                    ct_ico = make_vector_icon_label("lock", "#4338CA", 12)
                    ct_txt = QLabel("已加密记住密码 · 过期自动免密续期")
                    ct_txt.setStyleSheet(
                        "color: #4338CA; font-size: 11px; font-weight: 700; background: transparent; border: none;"
                    )
                    ct_l.addWidget(ct_ico, 0, Qt.AlignmentFlag.AlignVCenter)
                    ct_l.addWidget(ct_txt)
                    cred_row.addWidget(cred_tag)
                    cred_row.addStretch()
                    clear_pwd_btn = QPushButton("清除已存密码")
                    clear_pwd_btn.setObjectName("GhostButton")
                    clear_pwd_btn.clicked.connect(lambda _=False, e=acc.email: self._clear_pwd(e))
                    cred_row.addWidget(clear_pwd_btn)
                else:
                    cred_tag = QLabel("仅会话有效 · 未保存密码")
                    cred_tag.setObjectName("BadgeWarn")
                    cred_row.addWidget(cred_tag)
                    cred_row.addStretch()
                    save_pwd_btn = QPushButton("补充保存密码")
                    save_pwd_btn.setObjectName("SecondaryBlueBtn")
                    save_pwd_btn.setStyleSheet("padding: 3px 10px; font-size: 11px;")
                    save_pwd_btn.clicked.connect(lambda _=False, e=acc.email: self._open_login(e))
                    cred_row.addWidget(save_pwd_btn)

                rm_btn = QPushButton("移除")
                rm_btn.setObjectName("DangerGhostBtn")
                rm_btn.clicked.connect(lambda _=False, e=acc.email: self._remove_acc(e))
                cred_row.addWidget(rm_btn)

                card_l.addLayout(cred_row)
                self._root_layout.addWidget(card)

        footer_card = GlassCard(radius=15.0, alpha_top=112, alpha_bottom=80)
        footer_card.setObjectName("Card")
        btn_row = QHBoxLayout(footer_card)
        btn_row.setContentsMargins(14, 10, 14, 10)
        add_btn = QPushButton("添加 / 重新登录账号")
        add_btn.setObjectName("PrimaryButton")
        add_btn.setStyleSheet("padding: 8px 16px; font-size: 13px; border-radius: 9px;")
        add_btn.clicked.connect(lambda: self._open_login(""))

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)

        btn_row.addWidget(add_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        self._root_layout.addWidget(footer_card)

    def _switch_to(self, email: str) -> None:
        ok, msg = switch_account(email)
        if ok:
            self.account_changed.emit()
            self.accept()
        else:
            QMessageBox.warning(self, "切换失败", msg or "切换账号失败")

    def _clear_pwd(self, email: str) -> None:
        ret = QMessageBox.question(
            self,
            "清除已存密码",
            "仅清除本机加密保存的密码，当前登录会话仍会保留。\n确定继续吗？",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        clear_saved_password(email)
        self.account_changed.emit()
        self.accept()

    def _remove_acc(self, email: str) -> None:
        ret = QMessageBox.question(
            self,
            "确认移除",
            f"确定要移除账号 {format_account_display(email)} 及其本机凭证吗？",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        ok, msg = logout_account(email)
        if ok:
            self.account_changed.emit()
            self.accept()
        else:
            QMessageBox.warning(self, "移除失败", msg or "移除账号失败")

    def _open_login(self, prefill: str = "") -> None:
        target = prefill if prefill else ""
        dlg = AppleLoginDialog(prefill_email=target, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.account_changed.emit()
            self.accept()
