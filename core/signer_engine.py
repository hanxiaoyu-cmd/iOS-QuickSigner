"""Apple ID 登录 (Anisette v3 + GrandSlam SRP-6a)、开发者证书签发与 plumesign 离线重签安装引擎。"""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Optional

import requests
from PySide6.QtCore import QThread, Signal

from core.account_store import (
    SavedAccount,
    clear_saved_password,
    get_saved_password,
    load_account_state,
    remove_account,
    remove_selected_account,
    save_logged_in_account,
    switch_selected_account,
    update_account_team_id,
)
from core.apple_developer import (
    ensure_app_id_and_profile,
    ensure_certificate,
    ensure_device,
    list_teams,
)
from core.apple_gsa import (
    TwoFactorChallenge,
    begin_login,
    submit_2fa_code,
    trigger_sms_fallback,
)
from core.ipa_parser import parse_ipa
from core.paths import get_app_root, get_resource_path
from core.usbmux import CREATE_NO_WINDOW, list_connected_devices


PROJECT_ROOT = get_app_root()
BIN_DIR = PROJECT_ROOT / "bin"
PLUMESIGN_EXE = BIN_DIR / "plumesign.exe"
PLUMESIGN_VERSION = "v2.7.3"
PLUMESIGN_DOWNLOAD_URL = (
    f"https://github.com/claration/impactor/releases/download/{PLUMESIGN_VERSION}/plumesign-windows-x86_64.exe"
)

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
_INSTALL_PROGRESS_RE = re.compile(r"Installation progress:\s*(\d+)%", re.IGNORECASE)
_SAVED_PACKAGE_RE = re.compile(r"Saved signed package to:\s*(.+)", re.IGNORECASE)


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _build_env() -> dict[str, str]:
    env = os.environ.copy()
    env["RUST_LOG"] = "info"
    env["RUST_LOG_STYLE"] = "never"
    env["NO_COLOR"] = "1"
    return env


def ensure_plumesign_available(progress_cb=None) -> Path:
    """确保 plumesign.exe 可用：优先使用内置打包内核，其次本地 bin/，缺失则自动从 GitHub 下载。"""
    bundled_exe = get_resource_path("bin", "plumesign.exe")
    if bundled_exe.is_file() and bundled_exe.stat().st_size > 100_000:
        return bundled_exe
    if PLUMESIGN_EXE.is_file() and PLUMESIGN_EXE.stat().st_size > 100_000:
        return PLUMESIGN_EXE

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    if progress_cb:
        progress_cb("正在下载签名内核 plumesign.exe ...")

    tmp_path = PLUMESIGN_EXE.with_suffix(".exe.downloading")
    with requests.get(PLUMESIGN_DOWNLOAD_URL, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length") or 0)
        done = 0
        with open(tmp_path, "wb") as fp:
            for chunk in resp.iter_content(chunk_size=128 * 1024):
                if not chunk:
                    continue
                fp.write(chunk)
                done += len(chunk)
                if progress_cb and total > 0:
                    pct = int(done * 100 / total)
                    progress_cb(f"正在下载签名内核 ({pct}%)...")
    tmp_path.replace(PLUMESIGN_EXE)
    return PLUMESIGN_EXE


def parse_sign_progress_line(line: str) -> Optional[tuple[int, int, str]]:
    """解析 plumesign 单行日志，返回 (stage_idx 0..3, percent 0..100, 中文状态文本)。"""
    clean = _strip_ansi(line).strip()
    if not clean:
        return None
    low = clean.lower()

    if "installation complete!" in low:
        return (3, 100, "续签并覆盖安装完成！")
    if "saved signed package to:" in low:
        return (3, 100, "签名导出完成！")

    m = _INSTALL_PROGRESS_RE.search(clean)
    if m:
        p = max(0, min(100, int(m.group(1))))
        mapped = 65 + int(p * 0.34)
        return (3, mapped, f"正在通过 USB 覆盖安装到 iPhone ({p}%)...")

    if "installing to device" in low:
        return (3, 66, "正在通过 USB 上传并覆盖安装到 iPhone...")
    if "signing bundle" in low:
        return (2, 55, "正在重签名 IPA 应用与内部组件...")
    if "registering device" in low or "ensure_app_id" in low or "qh_get_profile" in low:
        return (1, 35, "正在向 Apple 注册设备与申请 7 天描述文件...")
    if "restoring session" in low:
        return (0, 15, "正在验证 Apple ID 会话与开发证书...")
    return None


def translate_error(raw_log: str) -> str:
    """将常见英文错误转换为清晰的中文解决建议。"""
    low = (raw_log or "").lower()

    if "no account selected" in low or "please login first" in low:
        return "尚未登录 Apple ID，请先点击右上角“登录 Apple ID”。"
    if "-23782" in low or "10.13 or later" in low:
        return "Apple 要求新版 macOS 标识 (-23782)。已自动切换为 macOS 13.6.7 标识，请直接重试登录。"
    if "-20101" in low or "-20970" in low or "account information was entered incorrectly" in low:
        return "Apple ID 账号或密码不正确，请核对后重试（手机号账号请确认密码与手机设置里一致）。"
    if "-1102" in low or "license agreement" in low or "terms of service" in low or "agree" in low and "developer" in low:
        return "该 Apple ID 尚未同意免费开发者协议，请先用浏览器访问 developer.apple.com 登录并勾选同意一次协议后再重试。"
    if (
        "invalid_grant" in low
        or "session expired" in low
        or "gs_token" in low
        or "unauthorized" in low
        or "22406" in low
        or "-22406" in low
        or "authentication" in low
    ):
        return "Apple ID 登录会话已过期或账号密码校验失败，请在右上角重新登录该 Apple ID 后重试。"
    if "bad2facode" in low or "incorrect verification code" in low or "invalid code" in low:
        return "双重认证（2FA）验证码不正确或已过期，请重新登录并输入最新 6 位验证码。"
    if ("10" in low and "app id" in low) or "maximum number of installed" in low or ("limit" in low and "app id" in low):
        return "已达到免费 Apple ID 每 7 天最多注册 10 个 App ID 的限制，请等待最旧的 App ID 过期或换用另一个 Apple ID。"
    if "maximum number of apps" in low or "3 apps" in low or "0xe800801e" in low or "e800801e" in low:
        return "免费 Apple ID 同一台 iPhone 最多同时安装 3 个自签应用（不含系统应用）。请先卸载手机上一个不常用的自签应用再重试。"
    if "devicelocked" in low or "device is locked" in low or "passcode" in low:
        return "iPhone 当前处于锁屏状态，请先解锁手机屏幕并保持亮屏后点击重试。"
    if "developer mode" in low or "0xe8008025" in low:
        return "iOS 16 及以上需要开启开发者模式：请在 iPhone【设置 → 隐私与安全性 → 开发者模式】中开启并重启手机。"
    if "no devices connected" in low or ("device id" in low and "not found" in low):
        return "未检测到已连接的 iPhone，请检查 USB 数据线是否插紧、手机是否已解锁并点击“信任此电脑”。"
    if "0xe8008015" in low or "0xe8008016" in low or "valid provisioning profile" in low or "entitlement" in low:
        return "描述文件或权限（Entitlements）校验未通过，可能使用了免费账号不支持的高级权限，或 Bundle ID 与已有描述文件冲突。"
    if "certificate" in low and ("revoked" in low or "maximum" in low or "limit" in low or "7460" in low):
        return "Apple 开发证书数量已达上限或被撤销，请稍后重试或清理旧证书。"
    if "timeout" in low or "timed out" in low or "connection refused" in low or "dns" in low or "reqwest" in low or "anisette" in low:
        return "连接 Apple 服务器或 Anisette 验证服务超时，请检查电脑网络连接（或代理设置）后重试。"
    if "pairing" in low or "invalid hostid" in low or "trust" in low:
        return "电脑与 iPhone 尚未完成信任配对，请重新拔插数据线，在 iPhone 弹窗上点击“信任”并输入锁屏密码。"
    if "not valid zip" in low or ("payload" in low and "missing" in low):
        return "IPA 文件结构无效或已损坏，请更换完整的 .ipa 文件。"

    lines = [_strip_ansi(ln).strip() for ln in (raw_log or "").splitlines() if ln.strip()]
    tail = "\n".join(lines[-4:]) if lines else "未知错误"
    return f"操作失败：{tail}"


def switch_account(email: str) -> tuple[bool, str]:
    return switch_selected_account(email)


def logout_account(email: Optional[str] = None) -> tuple[bool, str]:
    if email:
        return remove_account(email)
    return remove_selected_account()


def _is_session_expired_error(exc: Exception) -> bool:
    text = str(exc or "").lower()
    code_attr = str(getattr(exc, "code", "") or "")
    if code_attr in ("1100", "1101", "22406", "-22406"):
        return True
    keywords = (
        "1100",
        "1101",
        "22406",
        "session",
        "expired",
        "unauthorized",
        "authentication",
        "gs_token",
        "invalid_grant",
        "401",
        "403",
        "not logged in",
    )
    return any(k in text for k in keywords)


class AccountLoginWorker(QThread):
    """纯 Python 后台登录 Apple ID（Anisette v3 + GrandSlam SRP-6a + 2FA + 可选 DPAPI 记住凭证）。"""

    log_signal = Signal(str)
    need_2fa_signal = Signal(str, bool)  # (提示语, 是否允许点击 '改发短信')
    finished_signal = Signal(bool, str)

    def __init__(self, email: str, password: str, remember_password: bool = True, parent=None):
        super().__init__(parent)
        self.email = email.strip()
        self.password = password
        self.remember_password = remember_password
        self._response_queue: queue.Queue[Optional[str]] = queue.Queue()
        self._cancelled = False

    def submit_2fa_code(self, code: str) -> None:
        self._response_queue.put(code.strip())

    def cancel(self) -> None:
        self._cancelled = True
        self._response_queue.put(None)

    def run(self) -> None:
        try:
            self.log_signal.emit(f"正在通过 Anisette v3 (Mac OS X 15.1) 登录 Apple ID：{self.email} ...")
            result = begin_login(self.email, self.password)

            if self._cancelled:
                self.finished_signal.emit(False, "已取消登录。")
                return

            if isinstance(result, TwoFactorChallenge):
                challenge = result
                while True:
                    self.log_signal.emit("等待输入 6 位双重认证验证码...")
                    self.need_2fa_signal.emit(challenge.prompt, challenge.can_use_sms)
                    user_input = self._response_queue.get()
                    if user_input is None or self._cancelled:
                        self.finished_signal.emit(False, "已取消双重认证。")
                        return
                    if user_input.lower() == "sms":
                        self.log_signal.emit("正在请求 Apple 发送短信验证码...")
                        challenge = trigger_sms_fallback(challenge)
                        continue
                    self.log_signal.emit("正在向 Apple 校验 6 位验证码...")
                    session = submit_2fa_code(challenge, self.email, self.password, user_input)
                    break
            else:
                session = result

            self.log_signal.emit("验证通过，正在获取个人开发者团队 Team ID ...")
            team_id = ""
            try:
                teams = list_teams(session.adsid, session.xcode_gs_token)
                if teams:
                    team_id = str(teams[0].get("teamId") or "")
                    team_name = str(teams[0].get("name") or "")
                    self.log_signal.emit(f"已获取团队：{team_name or '个人团队'} ({team_id})")
            except Exception as team_exc:
                self.log_signal.emit(f"暂未读取到团队信息（续签时将自动重试）：{team_exc}")

            save_logged_in_account(
                email=session.email,
                adsid=session.adsid,
                xcode_gs_token=session.xcode_gs_token,
                first_name=session.first_name,
                team_id=team_id,
                password=self.password if self.remember_password else None,
                remember_password=self.remember_password,
            )
            if self.remember_password:
                self.log_signal.emit("登录成功，会话与加密凭证已保存到本机（DPAPI 加密）。")
            else:
                self.log_signal.emit("登录成功，会话已保存到本机（未保存密码）。")
            self.finished_signal.emit(True, f"Apple ID ({self.email}) 登录成功！")
        except Exception as exc:
            raw = str(exc)
            self.log_signal.emit(raw)
            self.finished_signal.emit(False, translate_error(raw))


class RenewWorker(QThread):
    """纯 Python 签发证书/描述文件（含会话过期静默重登与 2FA 接力）+ plumesign.exe 本地离线重签与安装。"""

    progress_signal = Signal(int, int, str)  # (stage_idx 0..3, percent 0..100, status_text)
    log_signal = Signal(str)
    need_2fa_signal = Signal(str, bool)  # (提示语, 是否允许点击 '改发短信')
    finished_signal = Signal(bool, str, str)  # (success, message, exported_ipa_path)

    def __init__(
        self,
        *,
        ipa_path: str,
        install_to_device: bool,
        device_udid: Optional[str] = None,
        export_ipa_path: Optional[str] = None,
        target_bundle_id: Optional[str] = None,
        custom_name: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.ipa_path = ipa_path
        self.install_to_device = install_to_device
        self.device_udid = device_udid
        self.export_ipa_path = export_ipa_path
        self.target_bundle_id = (target_bundle_id or "").strip() or None
        self.custom_name = (custom_name or "").strip() or None
        self._cancelled = False
        self._proc: Optional[subprocess.Popen] = None
        self._tfa_queue: queue.Queue[Optional[str]] = queue.Queue()

    def submit_2fa_code(self, code: str) -> None:
        self._tfa_queue.put(code.strip())

    def cancel(self) -> None:
        self._cancelled = True
        self._tfa_queue.put(None)
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def _auto_relogin(self, email: str) -> SavedAccount:
        saved_pwd = get_saved_password(email)
        if not saved_pwd:
            raise RuntimeError(
                "Apple 会话已过期，请点击右上角重新登录（勾选“自动记住登录凭证”后下次可自动续期）。"
            )
        self.progress_signal.emit(0, 16, "会话已过期，正在使用本机加密凭证自动刷新...")
        self.log_signal.emit("检测到 Apple 会话过期，正在使用本机 DPAPI 加密凭证自动重登...")
        result = begin_login(email, saved_pwd)
        if isinstance(result, TwoFactorChallenge):
            challenge = result
            while True:
                self.log_signal.emit("Apple 要求双重认证，请在弹窗中输入 6 位验证码...")
                self.need_2fa_signal.emit(challenge.prompt, challenge.can_use_sms)
                user_input = self._tfa_queue.get()
                if user_input is None or self._cancelled:
                    raise RuntimeError("已取消双重认证，续签中止。")
                if user_input.lower() == "sms":
                    self.log_signal.emit("正在请求 Apple 发送短信验证码...")
                    challenge = trigger_sms_fallback(challenge)
                    continue
                self.log_signal.emit("正在向 Apple 校验 6 位验证码...")
                session = submit_2fa_code(challenge, email, saved_pwd, user_input)
                break
        else:
            session = result

        team_id = ""
        try:
            teams = list_teams(session.adsid, session.xcode_gs_token)
            if teams:
                team_id = str(teams[0].get("teamId") or "")
        except Exception:
            pass

        save_logged_in_account(
            email=session.email,
            adsid=session.adsid,
            xcode_gs_token=session.xcode_gs_token,
            first_name=session.first_name,
            team_id=team_id,
            password=None,
            remember_password=None,  # 保留已有加密凭证
        )
        refreshed = load_account_state().selected_account
        if not refreshed:
            raise RuntimeError("自动刷新登录后未能读取账号状态。")
        self.log_signal.emit("已自动刷新 Apple ID 会话凭证，继续执行续签...")
        return refreshed

    def _provision_assets(
        self,
        acc: SavedAccount,
        orig_bundle_id: str,
        app_name: str,
        install_mode: bool,
        target_dev_udid: Optional[str],
        target_dev_name: str,
    ) -> tuple[str, str, Path, Path]:
        team_id = acc.team_id
        if not team_id:
            teams = list_teams(acc.adsid, acc.xcode_gs_token)
            if not teams:
                raise RuntimeError("该 Apple ID 下未查询到开发者团队，请先登录 developer.apple.com 同意协议。")
            team_id = str(teams[0].get("teamId") or "")
            update_account_team_id(acc.email, team_id)
        self.log_signal.emit(f"使用团队 Team ID：{team_id}")

        final_bundle_id = self.target_bundle_id or orig_bundle_id
        if final_bundle_id and team_id and not self.target_bundle_id and not final_bundle_id.endswith(f".{team_id}"):
            final_bundle_id = f"{final_bundle_id}.{team_id}"
        if not final_bundle_id:
            raise RuntimeError("未能确定目标 Bundle ID，请在高级选项中手动指定。")

        self.progress_signal.emit(0, 22, "正在准备 2048 位 Apple 开发证书...")
        identity_pem_path, cert_serial = ensure_certificate(
            acc.adsid, acc.xcode_gs_token, team_id, acc.email
        )
        self.log_signal.emit(f"开发证书已就绪 (serial={cert_serial})：{identity_pem_path.name}")

        if install_mode and target_dev_udid:
            self.progress_signal.emit(1, 34, f"正在向 Apple 注册设备 {target_dev_name} ...")
            ensure_device(acc.adsid, acc.xcode_gs_token, team_id, target_dev_udid, target_dev_name)
            self.log_signal.emit("设备 UDID 已就绪。")

        self.progress_signal.emit(1, 46, f"正在申请 7 天描述文件 ({final_bundle_id}) ...")
        profile_path = ensure_app_id_and_profile(
            acc.adsid, acc.xcode_gs_token, team_id, final_bundle_id, app_name, acc.email
        )
        self.log_signal.emit(f"描述文件已下载：{profile_path.name}")
        return team_id, final_bundle_id, identity_pem_path, profile_path

    def run(self) -> None:
        collected_logs: list[str] = []
        exported_path = self.export_ipa_path or ""
        stage_dir: Optional[Path] = None

        try:
            exe = ensure_plumesign_available(lambda msg: self.log_signal.emit(msg))

            acc_state = load_account_state()
            acc = acc_state.selected_account
            if not acc:
                self.finished_signal.emit(False, "尚未登录 Apple ID，请先点击右上角登录。", "")
                return

            if (not acc.adsid or not acc.xcode_gs_token) and acc.has_saved_password:
                acc = self._auto_relogin(acc.email)
            elif not acc.adsid or not acc.xcode_gs_token:
                self.finished_signal.emit(False, "尚未登录 Apple ID 或会话信息不完整，请重新登录。", "")
                return

            # 1) 解析 IPA 元数据
            ipa_info = parse_ipa(self.ipa_path)
            app_name = self.custom_name or ipa_info.app_name or "QuickRenew App"
            orig_bundle_id = ipa_info.bundle_id

            # 2) 获取实时 USB 设备
            live_mux_id: Optional[int] = None
            target_dev_udid: Optional[str] = None
            target_dev_name = "iPhone"
            if self.install_to_device:
                self.progress_signal.emit(0, 8, "正在检测实时 USB 设备通道...")
                devices = list_connected_devices(timeout=1.2, fetch_details=True)
                target_dev = None
                if devices:
                    if self.device_udid:
                        target_dev = next(
                            (d for d in devices if d.udid.lower() == self.device_udid.lower()),
                            None,
                        )
                    else:
                        target_dev = devices[0]
                if target_dev is None:
                    self.finished_signal.emit(
                        False,
                        "未检测到目标 iPhone（或连接已断开）。请确认已开启 Apple Mobile Device Service、数据线已连接、手机已解锁并点击“信任此电脑”。",
                        "",
                    )
                    return
                live_mux_id = target_dev.mux_device_id
                target_dev_udid = target_dev.udid
                target_dev_name = target_dev.name or "iPhone"
                self.log_signal.emit(f"已锁定设备：{target_dev_name} (DeviceID={live_mux_id}, UDID={target_dev_udid})")

            if self._cancelled:
                self.finished_signal.emit(False, "已取消续签操作。", "")
                return

            # 3) 签发证书/描述文件（会话失效时自动用 DPAPI 加密凭证静默重登并重试一次）
            self.progress_signal.emit(0, 14, "正在验证 Apple ID 会话与团队信息...")
            try:
                _team_id, final_bundle_id, identity_pem_path, profile_path = self._provision_assets(
                    acc, orig_bundle_id, app_name, self.install_to_device, target_dev_udid, target_dev_name
                )
            except Exception as prov_exc:
                if self._cancelled or not _is_session_expired_error(prov_exc):
                    raise
                if not acc.has_saved_password:
                    raise RuntimeError(
                        "Apple 会话已过期，请点击右上角重新登录（勾选“自动记住登录凭证”后下次可自动续期）。"
                    ) from prov_exc
                acc = self._auto_relogin(acc.email)
                _team_id, final_bundle_id, identity_pem_path, profile_path = self._provision_assets(
                    acc, orig_bundle_id, app_name, self.install_to_device, target_dev_udid, target_dev_name
                )

            if self._cancelled:
                self.finished_signal.emit(False, "已取消续签操作。", "")
                return

            # 7) 解压到临时目录并以 .app 目录模式调用 plumesign.exe（绕开 --pem 无 -o 参数校验并免去多余二次压缩）
            stage_dir = Path(tempfile.mkdtemp(prefix="quickrenew_stage_"))
            self.progress_signal.emit(2, 52, "正在解包 IPA 准备离线重签...")
            with zipfile.ZipFile(self.ipa_path, "r") as zf:
                zf.extractall(stage_dir)

            payload_dir = stage_dir / "Payload"
            app_candidates = (
                [p for p in payload_dir.iterdir() if p.is_dir() and p.name.endswith(".app")]
                if payload_dir.is_dir()
                else []
            )
            if not app_candidates:
                raise RuntimeError("解压后的 IPA 中未找到 Payload/*.app 目录。")
            app_bundle_dir = app_candidates[0]

            # 免费个人证书单描述文件不支持 PlugIns / Watch 扩展，存在时自动移除避免装机校验失败
            for ext_name in ("PlugIns", "Watch"):
                ext_dir = app_bundle_dir / ext_name
                if ext_dir.is_dir():
                    shutil.rmtree(ext_dir, ignore_errors=True)
                    self.log_signal.emit(f"已自动移除扩展目录 {ext_name}（免费账号单描述文件兼容性处理）。")

            cmd = [
                str(exe),
                "sign",
                "--package",
                str(app_bundle_dir),
                "--pem",
                str(identity_pem_path),
                "--provision",
                str(profile_path),
                "--custom-identifier",
                final_bundle_id,
            ]
            if self.custom_name:
                cmd.extend(["--custom-name", self.custom_name])
            if self.install_to_device and live_mux_id is not None:
                cmd.extend(["--register-and-install", "--udid", str(live_mux_id)])

            self.progress_signal.emit(2, 56, "正在本地高速重签名 IPA 应用与内部组件...")
            self.log_signal.emit("执行离线重签：" + " ".join(f'"{c}"' if " " in c else c for c in cmd))

            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                env=_build_env(),
                creationflags=CREATE_NO_WINDOW,
            )
            self._proc = proc

            fd = proc.stdout.fileno()
            pending_text = ""

            while True:
                if self._cancelled:
                    self.finished_signal.emit(False, "已取消续签操作。", "")
                    return
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                decoded = _strip_ansi(chunk.decode("utf-8", errors="replace"))
                pending_text += decoded
                collected_logs.append(decoded)

                while "\n" in pending_text:
                    line, pending_text = pending_text.split("\n", 1)
                    clean = line.strip()
                    if not clean:
                        continue
                    self.log_signal.emit(clean)

                    m_saved = _SAVED_PACKAGE_RE.search(clean)
                    if m_saved:
                        exported_path = m_saved.group(1).strip()

                    parsed = parse_sign_progress_line(clean)
                    if parsed:
                        self.progress_signal.emit(*parsed)

            if pending_text.strip():
                clean = pending_text.strip()
                self.log_signal.emit(clean)
                parsed = parse_sign_progress_line(clean)
                if parsed:
                    self.progress_signal.emit(*parsed)

            ret = proc.wait(timeout=30)
            full_log = "".join(collected_logs)

            if ret == 0:
                if self.export_ipa_path:
                    self.progress_signal.emit(3, 94, "正在打包导出已重签名的 IPA 文件...")
                    out_file = Path(self.export_ipa_path)
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(out_file, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                        for root, _dirs, files in os.walk(payload_dir):
                            for fname in files:
                                full_p = Path(root) / fname
                                arcname = full_p.relative_to(stage_dir).as_posix()
                                zout.write(full_p, arcname)
                    exported_path = str(out_file)
                    self.log_signal.emit(f"已导出重签名 IPA：{exported_path}")

                if self.install_to_device and self.export_ipa_path:
                    msg = "一键续签并覆盖安装成功！已同步导出备份 IPA。"
                elif self.install_to_device:
                    msg = "一键续签并覆盖安装成功！手机端原有应用数据已完整保留。"
                else:
                    msg = f"重签名并导出 IPA 成功：{exported_path}"
                self.progress_signal.emit(3, 100, msg)
                self.finished_signal.emit(True, msg, exported_path)
            else:
                self.finished_signal.emit(False, translate_error(full_log), "")
        except Exception as exc:
            raw = str(exc)
            self.log_signal.emit(raw)
            self.finished_signal.emit(False, translate_error(raw), "")
        finally:
            self._proc = None
            if stage_dir and stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)
