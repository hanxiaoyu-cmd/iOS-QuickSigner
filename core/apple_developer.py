"""纯 Python Apple Developer Services (QH65B2) 证书、设备注册与描述文件签发模块。"""

from __future__ import annotations

import plistlib
import re
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from core.anisette_v3 import get_anisette_headers
from core.apple_tls import ca_bundle
from core.paths import get_app_root, get_data_dir

PROJECT_ROOT = get_app_root()
CERTS_ROOT = get_data_dir() / "certs"

_BASE = "https://developerservices2.apple.com/services/QH65B2/"
_CLIENT_ID = "XABBG36SBA"
_PROTOCOL_VERSION = "QH65B2"
_USER_AGENT = "Xcode"
_XCODE_VERSION = "11.2 (11B41)"
_APP_INFO = "com.apple.gs.xcode.auth"
_MACHINE_NAME = "QuickRenew"


class DeveloperServicesError(RuntimeError):
    """Apple Developer Services API 错误。"""

    def __init__(self, code: Any, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass
class ProvisionAssets:
    team_id: str
    bundle_id: str
    identity_pem_path: Path
    profile_path: Path
    cert_serial: str


def _safe_slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]", "_", (text or "default").strip()) or "default"


def _sanitize_ascii_name(name: str, fallback: str = "QuickRenew") -> str:
    folded = unicodedata.normalize("NFKD", name or "")
    ascii_str = folded.encode("ascii", "ignore").decode("ascii")
    cleaned = "".join(ch for ch in ascii_str if ch.isascii() and (ch.isalnum() or ch == " "))
    cleaned = " ".join(cleaned.split())
    return (cleaned[:50] or fallback)


def _normalize_udid(udid: str) -> str:
    return (udid or "").replace("-", "").lower().strip()


def _request(
    endpoint: str,
    adsid: str,
    xcode_gs_token: str,
    params: Optional[dict[str, Any]] = None,
    team_id: Optional[str] = None,
) -> dict[str, Any]:
    ani = get_anisette_headers()
    headers = {
        "Content-Type": "text/x-xml-plist",
        "User-Agent": _USER_AGENT,
        "Accept": "text/x-xml-plist",
        "Accept-Language": "en-us",
        "X-Apple-App-Info": _APP_INFO,
        "X-Xcode-Version": _XCODE_VERSION,
        "X-Apple-I-Identity-Id": adsid,
        "X-Apple-GS-Token": xcode_gs_token,
        "X-Apple-I-Locale": ani.headers.get("X-Apple-Locale", "en_US"),
    }
    headers.update(ani.headers)

    body: dict[str, Any] = {
        "clientId": _CLIENT_ID,
        "protocolVersion": _PROTOCOL_VERSION,
        "requestId": str(uuid.uuid4()).upper(),
    }
    if team_id:
        body["teamId"] = team_id
    if params:
        body.update(params)

    resp = requests.post(
        f"{_BASE}{endpoint}?clientId={_CLIENT_ID}",
        headers=headers,
        data=plistlib.dumps(body),
        timeout=30,
        verify=ca_bundle(),
    )
    resp.raise_for_status()
    result = plistlib.loads(resp.content)
    if not isinstance(result, dict):
        raise DeveloperServicesError(-1, "开发者接口返回格式异常")

    rc = result.get("resultCode")
    if rc not in (0, None, "0"):
        msg = str(result.get("userString") or result.get("resultString") or "未知错误")
        raise DeveloperServicesError(rc, msg)
    return result


def list_teams(adsid: str, xcode_gs_token: str) -> list[dict[str, Any]]:
    res = _request("listTeams.action", adsid, xcode_gs_token)
    teams = res.get("teams")
    return teams if isinstance(teams, list) else []


def _extract_cert_der(cert_entry: dict[str, Any]) -> Optional[bytes]:
    for key in ("certContent", "certificateContent", "certificate"):
        val = cert_entry.get(key)
        if isinstance(val, (bytes, bytearray)):
            return bytes(val)
        if isinstance(val, dict):
            inner = val.get("certContent") or val.get("certificateContent")
            if isinstance(inner, (bytes, bytearray)):
                return bytes(inner)
    return None


def _pub_der(obj: Any) -> bytes:
    return obj.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _find_matching_cert(
    certs: list[dict[str, Any]], private_key: rsa.RSAPrivateKey
) -> tuple[Optional[bytes], Optional[str]]:
    my_pub = _pub_der(private_key)
    for entry in certs:
        der = _extract_cert_der(entry)
        if not der:
            continue
        try:
            parsed = x509.load_der_x509_certificate(der)
            if _pub_der(parsed) == my_pub:
                return der, str(entry.get("serialNumber") or "")
        except Exception:
            continue
    return None, None


def _generate_key_and_csr() -> tuple[rsa.RSAPrivateKey, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(
            x509.Name(
                [
                    x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
                    x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "STATE"),
                    x509.NameAttribute(NameOID.LOCALITY_NAME, "LOCAL"),
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "QuickRenew"),
                    x509.NameAttribute(NameOID.COMMON_NAME, "CN"),
                ]
            )
        )
        .sign(key, hashes.SHA256())
    )
    return key, csr.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _write_identity_pem(cert_dir: Path, key: rsa.RSAPrivateKey, cert_der: bytes) -> tuple[Path, Path]:
    cert_dir.mkdir(parents=True, exist_ok=True)
    key_path = cert_dir / "key.pem"
    identity_path = cert_dir / "identity.pem"

    # plumesign.exe 严格要求 PKCS#8 格式的 "-----BEGIN PRIVATE KEY-----" 标签
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_pem = x509.load_der_x509_certificate(cert_der).public_bytes(serialization.Encoding.PEM)

    key_path.write_bytes(key_pem)
    identity_path.write_bytes(cert_pem.rstrip() + b"\n" + key_pem.lstrip())
    return key_path, identity_path


def ensure_certificate(
    adsid: str, xcode_gs_token: str, team_id: str, account_slug: str
) -> tuple[Path, str]:
    """复用本地匹配的 2048 位 RSA 开发证书，若不存在则自动向 Apple 申请并保存为 identity.pem。"""
    cert_dir = CERTS_ROOT / _safe_slug(account_slug) / _safe_slug(team_id)
    cert_dir.mkdir(parents=True, exist_ok=True)
    key_path = cert_dir / "key.pem"

    certs = _request("ios/listAllDevelopmentCerts.action", adsid, xcode_gs_token, team_id=team_id).get("certificates") or []

    if key_path.is_file():
        try:
            existing_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            if isinstance(existing_key, rsa.RSAPrivateKey):
                cert_der, serial = _find_matching_cert(certs, existing_key)
                if cert_der:
                    _, identity_path = _write_identity_pem(cert_dir, existing_key, cert_der)
                    return identity_path, serial or ""
        except Exception:
            pass

    key, csr_pem = _generate_key_and_csr()
    try:
        _request(
            "ios/submitDevelopmentCSR.action",
            adsid,
            xcode_gs_token,
            {"csrContent": csr_pem, "machineId": str(uuid.uuid4()), "machineName": _MACHINE_NAME},
            team_id=team_id,
        )
    except DeveloperServicesError as exc:
        if str(exc.code) == "7460" or "already have a current" in exc.message.lower():
            # 证书满时优先吊销本工具创建的历史证书，其次吊销最早的一张开发证书
            ours = [c for c in certs if c.get("machineName") == _MACHINE_NAME and c.get("serialNumber")]
            candidates = ours or [c for c in certs if c.get("serialNumber")]
            revoked = False
            for c in candidates:
                try:
                    _request(
                        "ios/revokeDevelopmentCert.action",
                        adsid,
                        xcode_gs_token,
                        {"serialNumber": str(c["serialNumber"])},
                        team_id=team_id,
                    )
                    revoked = True
                    break
                except DeveloperServicesError:
                    continue
            if not revoked:
                raise
            _request(
                "ios/submitDevelopmentCSR.action",
                adsid,
                xcode_gs_token,
                {"csrContent": csr_pem, "machineId": str(uuid.uuid4()), "machineName": _MACHINE_NAME},
                team_id=team_id,
            )
        else:
            raise

    refreshed = _request("ios/listAllDevelopmentCerts.action", adsid, xcode_gs_token, team_id=team_id).get("certificates") or []
    cert_der, serial = _find_matching_cert(refreshed, key)
    if not cert_der:
        raise DeveloperServicesError(-1, "申请证书后未能从 Apple 获取证书内容")

    _, identity_path = _write_identity_pem(cert_dir, key, cert_der)
    return identity_path, serial or ""


def ensure_device(
    adsid: str, xcode_gs_token: str, team_id: str, udid: str, device_name: str
) -> None:
    target = _normalize_udid(udid)
    devices = _request("ios/listDevices.action", adsid, xcode_gs_token, team_id=team_id).get("devices") or []
    for d in devices:
        if _normalize_udid(str(d.get("deviceNumber") or "")) == target:
            return
    try:
        _request(
            "ios/addDevice.action",
            adsid,
            xcode_gs_token,
            {"deviceNumber": udid, "name": _sanitize_ascii_name(device_name, "iPhone")},
            team_id=team_id,
        )
    except DeveloperServicesError as exc:
        if "already exist" not in exc.message.lower():
            raise


def ensure_app_id_and_profile(
    adsid: str,
    xcode_gs_token: str,
    team_id: str,
    bundle_id: str,
    app_name: str,
    account_slug: str,
) -> Path:
    app_ids = _request("ios/listAppIds.action", adsid, xcode_gs_token, team_id=team_id).get("appIds") or []
    matched = next((a for a in app_ids if a.get("identifier") == bundle_id), None)

    if matched is None:
        try:
            res = _request(
                "ios/addAppId.action",
                adsid,
                xcode_gs_token,
                {"identifier": bundle_id, "name": _sanitize_ascii_name(app_name, "QuickRenew App")},
                team_id=team_id,
            )
            matched = res.get("appId")
        except DeveloperServicesError:
            app_ids = _request("ios/listAppIds.action", adsid, xcode_gs_token, team_id=team_id).get("appIds") or []
            matched = next((a for a in app_ids if a.get("identifier") == bundle_id), None)
            if matched is None:
                raise

    if not isinstance(matched, dict):
        raise DeveloperServicesError(-1, f"未能注册或查找 App ID：{bundle_id}")

    app_id_id = str(matched.get("appIdId") or matched.get("identifier") or "")
    if not app_id_id:
        raise DeveloperServicesError(-1, f"App ID 缺少 appIdId：{bundle_id}")

    prof_res = _request(
        "ios/downloadTeamProvisioningProfile.action",
        adsid,
        xcode_gs_token,
        {"appIdId": app_id_id},
        team_id=team_id,
    )
    prof = prof_res.get("provisioningProfile") or {}
    encoded = prof.get("encodedProfile")
    if not isinstance(encoded, (bytes, bytearray)):
        raise DeveloperServicesError(-1, "Apple 未返回描述文件数据 (encodedProfile)")

    cert_dir = CERTS_ROOT / _safe_slug(account_slug) / _safe_slug(team_id)
    cert_dir.mkdir(parents=True, exist_ok=True)
    profile_path = cert_dir / f"{_safe_slug(bundle_id)}.mobileprovision"
    profile_path.write_bytes(bytes(encoded))
    return profile_path
