"""Apple ID 账户状态读取、历史记录持久化与目标 Bundle ID 智能固定模块。"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional


from core.credentials import protect_secret, unprotect_secret
from core.paths import get_app_root, get_data_dir


PROJECT_ROOT = get_app_root()
DATA_DIR = get_data_dir()
ICONS_DIR = DATA_DIR / "icons"
HISTORY_PATH = DATA_DIR / "history.json"
ACCOUNTS_PATH = DATA_DIR / "accounts.json"
UI_PREFS_PATH = DATA_DIR / "ui_prefs.json"


def get_plume_data_dir() -> Path:
    return DATA_DIR


def get_plume_accounts_path() -> Path:
    return ACCOUNTS_PATH


@dataclass
class SavedAccount:
    email: str
    first_name: str = ""
    team_id: str = ""
    adsid: str = ""
    xcode_gs_token: str = ""
    is_selected: bool = False
    has_saved_password: bool = False
    last_login_iso: str = ""


@dataclass
class AccountState:
    selected_email: Optional[str]
    selected_account: Optional[SavedAccount]
    accounts: list[SavedAccount]

    @property
    def is_logged_in(self) -> bool:
        return self.selected_account is not None


def _load_raw_accounts_doc() -> dict:
    path = get_plume_accounts_path()
    if not path.is_file():
        return {"selected_account": None, "accounts": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"selected_account": None, "accounts": {}}
        if not isinstance(raw.get("accounts"), dict):
            raw["accounts"] = {}
        return raw
    except Exception:
        return {"selected_account": None, "accounts": {}}


def _save_raw_accounts_doc(doc: dict) -> None:
    path = get_plume_accounts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def save_logged_in_account(
    *,
    email: str,
    adsid: str,
    xcode_gs_token: str,
    first_name: str = "",
    team_id: str = "",
    password: Optional[str] = None,
    remember_password: Optional[bool] = None,
) -> None:
    """保存或更新已登录的 Apple ID 会话并设为当前选中账号（可选 DPAPI 加密保存密码）。"""
    doc = _load_raw_accounts_doc()
    clean_email = email.strip()
    existing = doc["accounts"].get(clean_email) or {}
    merged_team = team_id.strip() or str(existing.get("team_id") or "").strip()

    if remember_password is True and password:
        encrypted_pwd = protect_secret(password)
        remember_flag = True
    elif remember_password is False:
        encrypted_pwd = ""
        remember_flag = False
    else:
        encrypted_pwd = str(existing.get("encrypted_password") or "")
        remember_flag = bool(existing.get("remember_password", bool(encrypted_pwd)))

    doc["accounts"][clean_email] = {
        "email": clean_email,
        "first_name": first_name.strip() or str(existing.get("first_name") or "").strip(),
        "adsid": adsid.strip(),
        "xcode_gs_token": xcode_gs_token.strip(),
        "team_id": merged_team,
        "encrypted_password": encrypted_pwd,
        "remember_password": remember_flag,
        "last_login_iso": datetime.now(timezone.utc).isoformat(),
    }
    doc["selected_account"] = clean_email
    _save_raw_accounts_doc(doc)


def get_saved_password(email: str) -> Optional[str]:
    """读取并解密指定账号在本机保存的 DPAPI 加密密码。"""
    doc = _load_raw_accounts_doc()
    target = (email or "").strip().lower()
    if not target:
        return None
    for k, info in doc["accounts"].items():
        if not isinstance(info, dict):
            continue
        if k.lower() == target or str(info.get("email") or "").lower() == target:
            enc = str(info.get("encrypted_password") or "")
            if not enc:
                return None
            pwd = unprotect_secret(enc)
            return pwd if pwd else None
    return None


def clear_saved_password(email: str) -> None:
    """仅清除指定账号保存的加密密码，保留当前有效会话 Token。"""
    doc = _load_raw_accounts_doc()
    target = (email or "").strip().lower()
    changed = False
    for k, info in doc["accounts"].items():
        if not isinstance(info, dict):
            continue
        if k.lower() == target or str(info.get("email") or "").lower() == target:
            info["encrypted_password"] = ""
            info["remember_password"] = False
            changed = True
            break
    if changed:
        _save_raw_accounts_doc(doc)


def update_account_team_id(email: str, team_id: str) -> None:
    doc = _load_raw_accounts_doc()
    key = email.strip()
    if key in doc["accounts"] and team_id.strip():
        doc["accounts"][key]["team_id"] = team_id.strip()
        _save_raw_accounts_doc(doc)


def switch_selected_account(email: str) -> tuple[bool, str]:
    doc = _load_raw_accounts_doc()
    target = email.strip()
    for k in doc["accounts"]:
        if k.lower() == target.lower():
            doc["selected_account"] = k
            _save_raw_accounts_doc(doc)
            return (True, f"已切换到账号：{k}")
    return (False, f"未找到账号：{target}")


def remove_account(email: str) -> tuple[bool, str]:
    doc = _load_raw_accounts_doc()
    target = (email or "").strip().lower()
    matched_key = next((k for k in doc["accounts"] if k.lower() == target), None)
    if not matched_key:
        return (False, f"未找到账号：{email}")
    doc["accounts"].pop(matched_key, None)
    if (doc.get("selected_account") or "").lower() == target:
        remaining = list(doc["accounts"].keys())
        doc["selected_account"] = remaining[0] if remaining else None
    _save_raw_accounts_doc(doc)
    return (True, f"已移除账号：{matched_key}")


def remove_selected_account() -> tuple[bool, str]:
    doc = _load_raw_accounts_doc()
    sel = doc.get("selected_account")
    if not sel or sel not in doc["accounts"]:
        return (False, "当前没有已登录的账号")
    return remove_account(sel)


def load_ui_prefs(prefs_path: Optional[Path] = None) -> dict:
    path = prefs_path or UI_PREFS_PATH
    defaults = {"last_ipa_path": "", "install_mode": True, "backup_export": False}
    if not path.is_file():
        return defaults
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            defaults.update(raw)
    except Exception:
        pass
    return defaults


def save_ui_prefs(prefs_path: Optional[Path] = None, **kwargs) -> None:
    path = prefs_path or UI_PREFS_PATH
    prefs = load_ui_prefs(path)
    prefs.update(kwargs)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")


def load_account_state() -> AccountState:
    """读取 data\\accounts.json 中的 Apple ID 状态。"""
    raw = _load_raw_accounts_doc()
    selected_email = raw.get("selected_account")
    if not isinstance(selected_email, str) or not selected_email.strip():
        selected_email = None

    raw_accounts = raw.get("accounts")
    accounts: list[SavedAccount] = []
    selected_obj: Optional[SavedAccount] = None

    if isinstance(raw_accounts, dict):
        for email_key, info in raw_accounts.items():
            if not isinstance(info, dict):
                continue
            email = str(info.get("email") or email_key).strip()
            enc_pwd = str(info.get("encrypted_password") or "")
            has_pwd = bool(enc_pwd and enc_pwd.startswith("dpapi:"))
            acc = SavedAccount(
                email=email,
                first_name=str(info.get("first_name") or "").strip(),
                team_id=str(info.get("team_id") or "").strip(),
                adsid=str(info.get("adsid") or "").strip(),
                xcode_gs_token=str(info.get("xcode_gs_token") or "").strip(),
                is_selected=(selected_email is not None and email.lower() == selected_email.lower()),
                has_saved_password=has_pwd,
                last_login_iso=str(info.get("last_login_iso") or "").strip(),
            )
            accounts.append(acc)
            if acc.is_selected:
                selected_obj = acc

    accounts.sort(key=lambda a: (0 if a.is_selected else 1, a.email.lower()))
    return AccountState(
        selected_email=selected_obj.email if selected_obj else None,
        selected_account=selected_obj,
        accounts=accounts,
    )


@dataclass
class RenewRecord:
    ipa_path: str
    app_name: str
    version: str
    orig_bundle_id: str
    signed_bundle_id: str
    account_email: str
    team_id: str
    renewed_at_iso: str
    expires_at_iso: str
    icon_cache_path: str = ""
    mode: str = "install"  # "install" | "export" | "both"

    @property
    def expires_dt(self) -> Optional[datetime]:
        try:
            dt = datetime.fromisoformat(self.expires_at_iso.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            return None

    @property
    def seconds_left(self) -> float:
        exp = self.expires_dt
        if exp is None:
            return -1.0
        return (exp - datetime.now(timezone.utc)).total_seconds()

    @property
    def days_left(self) -> float:
        return self.seconds_left / 86400.0

    @property
    def remaining_badge(self) -> tuple[str, str]:
        """返回 (展示文字, 状态键: ok | warn | expired)。"""
        sec = self.seconds_left
        if sec <= 0:
            return ("已过期", "expired")
        hours = sec / 3600.0
        if hours < 24:
            return (f"剩 {max(1, int(hours))} 小时", "warn")
        days = int(hours // 24)
        rem_h = int(hours % 24)
        if days <= 1:
            return (f"剩 {days} 天 {rem_h} 小时", "warn")
        return (f"剩余 {days} 天", "ok")


def load_history(history_path: Optional[Path] = None) -> list[RenewRecord]:
    path = history_path or HISTORY_PATH
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    records: list[RenewRecord] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            records.append(
                RenewRecord(
                    ipa_path=str(item.get("ipa_path") or ""),
                    app_name=str(item.get("app_name") or ""),
                    version=str(item.get("version") or ""),
                    orig_bundle_id=str(item.get("orig_bundle_id") or ""),
                    signed_bundle_id=str(item.get("signed_bundle_id") or ""),
                    account_email=str(item.get("account_email") or ""),
                    team_id=str(item.get("team_id") or ""),
                    renewed_at_iso=str(item.get("renewed_at_iso") or ""),
                    expires_at_iso=str(item.get("expires_at_iso") or ""),
                    icon_cache_path=str(item.get("icon_cache_path") or ""),
                    mode=str(item.get("mode") or "install"),
                )
            )
        except Exception:
            continue
    return records


def save_history(records: list[RenewRecord], history_path: Optional[Path] = None) -> None:
    path = history_path or HISTORY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    data = [asdict(r) for r in records]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def cache_icon_bytes(bundle_id: str, png_bytes: Optional[bytes]) -> str:
    if not png_bytes:
        return ""
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", bundle_id or "app")
    out_path = ICONS_DIR / f"{safe_name}.png"
    try:
        out_path.write_bytes(png_bytes)
        return str(out_path)
    except Exception:
        return ""


def record_renewal(
    *,
    ipa_path: str,
    app_name: str,
    version: str,
    orig_bundle_id: str,
    signed_bundle_id: str,
    account_email: str,
    team_id: str,
    icon_png_bytes: Optional[bytes] = None,
    mode: str = "install",
    days_valid: int = 7,
    history_path: Optional[Path] = None,
) -> RenewRecord:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=days_valid)
    icon_path = cache_icon_bytes(orig_bundle_id or app_name, icon_png_bytes)

    new_rec = RenewRecord(
        ipa_path=ipa_path,
        app_name=app_name,
        version=version,
        orig_bundle_id=orig_bundle_id,
        signed_bundle_id=signed_bundle_id,
        account_email=account_email,
        team_id=team_id,
        renewed_at_iso=now.isoformat(),
        expires_at_iso=expires.isoformat(),
        icon_cache_path=icon_path,
        mode=mode,
    )

    records = load_history(history_path)
    filtered = [
        r
        for r in records
        if not (
            r.orig_bundle_id == orig_bundle_id
            and r.account_email.lower() == account_email.lower()
            and orig_bundle_id
        )
    ]
    filtered.insert(0, new_rec)
    save_history(filtered[:30], history_path)
    return new_rec


def remove_history_record(orig_bundle_id: str, account_email: str, history_path: Optional[Path] = None) -> None:
    records = load_history(history_path)
    filtered = [
        r
        for r in records
        if not (r.orig_bundle_id == orig_bundle_id and r.account_email.lower() == account_email.lower())
    ]
    save_history(filtered, history_path)


def resolve_target_bundle_id(
    orig_bundle_id: str,
    account_email: Optional[str],
    team_id: Optional[str],
    custom_override: Optional[str] = None,
    history_records: Optional[list[RenewRecord]] = None,
) -> str:
    """智能确定目标重签名 Bundle ID，确保同账号续签覆盖安装保留数据且绝不重复追加 TeamID。"""
    if custom_override and custom_override.strip():
        return custom_override.strip()

    orig = (orig_bundle_id or "").strip()
    if not orig:
        return ""

    email = (account_email or "").strip().lower()
    tid = (team_id or "").strip()

    records = history_records if history_records is not None else load_history()
    if email:
        for rec in records:
            if (
                rec.orig_bundle_id == orig
                and rec.account_email.lower() == email
                and rec.signed_bundle_id.strip()
            ):
                return rec.signed_bundle_id.strip()

    if tid and orig.endswith(f".{tid}"):
        return orig

    if tid:
        return f"{orig}.{tid}"

    return orig


def _norm_path_for_match(path_str: str) -> str:
    text = (path_str or "").strip()
    if not text:
        return ""
    try:
        return os.path.normcase(os.path.abspath(text))
    except Exception:
        return text.lower()


def has_signing_history(
    orig_bundle_id: str,
    ipa_path: str = "",
    account_email: Optional[str] = None,
    team_id: Optional[str] = None,
    embedded_team_id: Optional[str] = None,
    history_records: Optional[list[RenewRecord]] = None,
) -> bool:
    """判断当前 IPA 是否在历史上有过签名记录（True=续签，False=首次下签）。"""
    orig = (orig_bundle_id or "").strip()
    email = (account_email or "").strip().lower()
    tid = (team_id or "").strip()
    emb_tid = (embedded_team_id or "").strip()
    norm_ipa = _norm_path_for_match(ipa_path)

    # 若 IPA 已嵌入当前团队的签名或 Bundle ID 已携带当前 Team ID，则视为续签
    if tid and (emb_tid == tid or (orig and orig.endswith(f".{tid}"))):
        return True

    records = history_records if history_records is not None else load_history()
    for rec in records:
        if email and rec.account_email.strip().lower() != email:
            continue
        if orig and (rec.orig_bundle_id.strip() == orig or rec.signed_bundle_id.strip() == orig):
            return True
        if norm_ipa and _norm_path_for_match(rec.ipa_path) == norm_ipa:
            return True

    return False
