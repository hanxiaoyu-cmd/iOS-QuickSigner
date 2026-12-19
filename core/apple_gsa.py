"""纯 Python Apple GrandSlam (SRP-6a) 登录、双重认证 (2FA) 与 Xcode Token 换取模块。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import plistlib
import re
from dataclasses import dataclass, field
from typing import Any, Optional

import requests
import srp._pysrp as srp
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from requests.adapters import HTTPAdapter

from core.anisette_v3 import (
    AnisetteBundle,
    enable_newer_mac_identity,
    get_anisette_headers,
)
from core.apple_tls import ca_bundle

# 配置 Apple 变体 SRP-6a（SHA-256、2048 位群、x 计算不含用户名）
srp.rfc5054_enable()
srp.no_username_in_x()

_GS_ENDPOINT = "https://gsa.apple.com/grandslam/GsService2"
_TRUSTED_TRIGGER = "https://gsa.apple.com/auth/verify/trusteddevice"
_VALIDATE = "https://gsa.apple.com/grandslam/GsService2/validate"
_SMS_ENDPOINT = "https://gsa.apple.com/auth/verify/phone"
_SMS_SUBMIT = "https://gsa.apple.com/auth/verify/phone/securitycode"
_AUTH_INFO = "https://gsa.apple.com/auth"

_XCODE_APP_INFO = "com.apple.gs.xcode.auth"
_XCODE_VERSION = "11.2 (11B41)"
_BLOCKED_XCODE_RE = re.compile(r"com\.apple\.dt\.Xcode/[^)\s>]+")
_PLIST_PROLOG = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
    b'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
)
_EC_NEWER_MAC_REQUIRED = -23782
_HSC_CODE_ALREADY_SENT = 409
_SMS_CODE_STILL_VALID = frozenset({"-22979", "-22981"})


class GsaError(RuntimeError):
    """Apple GrandSlam 认证或 2FA 校验错误。"""


@dataclass
class AuthSessionResult:
    email: str
    adsid: str
    xcode_gs_token: str
    first_name: str = ""
    last_name: str = ""


@dataclass
class TwoFactorChallenge:
    email: str
    adsid: str
    idms_token: str
    method: str  # "trusteddevice" | "sms"
    phone_id: int = 1
    can_use_sms: bool = False
    trusted_phones: list[dict[str, Any]] = field(default_factory=list)
    prompt: str = "请输入 6 位双重认证验证码："
    already_sent_code: bool = False


def _loads_plist(raw: bytes) -> dict[str, Any]:
    try:
        parsed = plistlib.loads(raw)
    except Exception:
        parsed = plistlib.loads(_PLIST_PROLOG + raw)
    return parsed if isinstance(parsed, dict) else {}


def _is_html(content: bytes) -> bool:
    head = content.lstrip()[:64].lower()
    return head.startswith(b"<html") or head.startswith(b"<!doctype")


def _gsa_client_info(value: str) -> str:
    return _BLOCKED_XCODE_RE.sub("com.apple.akd/1.0", value or "")


def _cpd(headers: dict[str, str]) -> dict[str, Any]:
    cpd: dict[str, Any] = {
        "bootstrap": True,
        "icscrec": True,
        "pbe": False,
        "prkgen": True,
        "svct": "iCloud",
        "loc": headers.get("X-Apple-Locale", "zh_CN"),
    }
    for k, v in headers.items():
        if k != "X-MMe-Client-Info":
            cpd[k] = v
    return cpd


def _gsa_http_once(
    method: str, url: str, *, headers: dict[str, str], data: Optional[bytes] = None
) -> requests.Response:
    req_headers = dict(headers)
    req_headers["Connection"] = "close"
    with requests.Session() as sess:
        adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1, max_retries=0)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        resp = sess.request(
            method,
            url,
            headers=req_headers,
            data=data,
            timeout=30,
            verify=ca_bundle(),
        )
        _ = resp.content
        return resp


def _is_spent_503(resp: requests.Response) -> bool:
    if resp.status_code != 503:
        return False
    ctype = (resp.headers.get("Content-Type") or "").lower()
    return "html" in ctype or _is_html(resp.content)


def _gsa_http(
    method: str, url: str, *, headers: dict[str, str], data: Optional[bytes] = None
) -> requests.Response:
    resp = _gsa_http_once(method, url, headers=headers, data=data)
    if _is_spent_503(resp):
        resp = _gsa_http_once(method, url, headers=headers, data=data)
    return resp


def _gs_request(params: dict[str, Any], bundle: AnisetteBundle) -> dict[str, Any]:
    body = {
        "Header": {"Version": "1.0.1"},
        "Request": {"cpd": _cpd(bundle.headers), **params},
    }
    req_headers = {
        "Content-Type": "text/x-xml-plist",
        "Accept": "*/*",
        "User-Agent": bundle.user_agent,
        "X-MMe-Client-Info": _gsa_client_info(bundle.client_info),
    }
    resp = _gsa_http("POST", _GS_ENDPOINT, headers=req_headers, data=plistlib.dumps(body))
    if _is_spent_503(resp):
        raise GsaError("Apple 认证服务返回 HTTP 503，请稍后重试。")
    if resp.status_code >= 400:
        raise GsaError(f"Apple 认证请求失败 (HTTP {resp.status_code})。")
    if _is_html(resp.content):
        raise GsaError("Apple 返回了异常 HTML 页面，请稍后重试。")
    parsed = _loads_plist(resp.content)
    res_body = parsed.get("Response")
    if not isinstance(res_body, dict):
        raise GsaError("无法解析 Apple GrandSlam 响应。")
    return res_body


def _status_ec(response: dict[str, Any]) -> int:
    status = response.get("Status", response)
    if isinstance(status, dict):
        try:
            return int(status.get("ec", 0) or 0)
        except Exception:
            return -1
    return 0


def _check_status(response: dict[str, Any]) -> None:
    status = response.get("Status", response)
    if not isinstance(status, dict):
        return
    ec = _status_ec(response)
    if ec != 0:
        em = status.get("em") or "未知错误"
        raise GsaError(f"Authentication SRP error {ec}: {em}")


def _derive_password(password: str, salt: bytes, iterations: int, s2k_fo: bool) -> bytes:
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    if s2k_fo:
        digest = digest.hex().encode("utf-8")
    return hashlib.pbkdf2_hmac("sha256", digest, salt, iterations, 32)


def _session_hmac(session_key: bytes, label: str) -> bytes:
    return hmac.new(session_key, label.encode("utf-8"), hashlib.sha256).digest()


def _decrypt_spd(session_key: bytes, data: bytes) -> dict[str, Any]:
    key = _session_hmac(session_key, "extra data key:")
    iv = _session_hmac(session_key, "extra data iv:")[:16]
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    dec = cipher.decryptor()
    raw = dec.update(data) + dec.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    raw = unpadder.update(raw) + unpadder.finalize()
    return _loads_plist(raw)


def _decrypt_gcm(sk: bytes, encrypted: bytes) -> bytes:
    if len(encrypted) < 35 or encrypted[:3] != b"XYZ":
        raise GsaError("App Token 密文格式异常。")
    iv = encrypted[3:19]
    ciphertext_and_tag = encrypted[19:]
    return AESGCM(sk).decrypt(iv, ciphertext_and_tag, b"XYZ")


def _identity_token(adsid: str, idms_token: str) -> str:
    return base64.b64encode(f"{adsid}:{idms_token}".encode("utf-8")).decode("ascii")


def _twofa_headers(adsid: str, idms_token: str, bundle: AnisetteBundle, sms: bool = False) -> dict[str, str]:
    out = {
        "Content-Type": "application/json; charset=utf-8" if sms else "text/x-xml-plist",
        "Accept": "application/json, text/html" if sms else "text/x-xml-plist",
        "Accept-Language": "en-us",
        "User-Agent": "Xcode",
        "X-Apple-Identity-Token": _identity_token(adsid, idms_token),
        "X-Apple-App-Info": _XCODE_APP_INFO,
        "X-Xcode-Version": _XCODE_VERSION,
    }
    out.update(bundle.headers)
    out["X-MMe-Client-Info"] = _gsa_client_info(out.get("X-MMe-Client-Info", ""))
    if sms:
        out["Content-Type"] = "application/json; charset=utf-8"
    return out


def _json_error_info(resp: requests.Response) -> tuple[Optional[str], Optional[str]]:
    try:
        parsed = json.loads(resp.content)
        errs = parsed.get("serviceErrors") if isinstance(parsed, dict) else None
        if isinstance(errs, list) and errs and isinstance(errs[0], dict):
            code = str(errs[0].get("code")) if errs[0].get("code") is not None else None
            msg = ": ".join(
                p.strip()
                for p in (errs[0].get("title"), errs[0].get("message"))
                if isinstance(p, str) and p.strip()
            )
            return code, msg or None
    except Exception:
        pass
    return None, None


def _authenticate_once(
    username: str, password: str, bundle: AnisetteBundle
) -> tuple[dict[str, Any], Optional[str], bool, AnisetteBundle]:
    """执行一次完整 SRP-6a 握手，遇到 -23782 自动切换 macOS 13.6.7 标识重试。"""
    uname = username.strip().lower()
    usr = srp.User(uname, b"", hash_alg=srp.SHA256, ng_type=srp.NG_2048)
    _, a_pub = usr.start_authentication()

    init_params = {"A2k": a_pub, "ps": ["s2k", "s2k_fo"], "u": uname, "o": "init"}
    init = _gs_request(init_params, bundle)

    if _status_ec(init) == _EC_NEWER_MAC_REQUIRED:
        enable_newer_mac_identity()
        bundle = get_anisette_headers(force_newer_mac=True)
        init = _gs_request(init_params, bundle)

    _check_status(init)

    protocol = init.get("sp", "s2k")
    if protocol not in ("s2k", "s2k_fo"):
        raise GsaError(f"不支持的 SRP 协议：{protocol}")

    usr.p = _derive_password(password, init["s"], int(init["i"]), protocol == "s2k_fo")
    m1 = usr.process_challenge(init["s"], init["B"])
    if m1 is None:
        raise GsaError("SRP 挑战处理失败。")

    complete = _gs_request(
        {"c": init["c"], "M1": m1, "u": uname, "o": "complete"}, bundle
    )
    _check_status(complete)

    usr.verify_session(complete["M2"])
    if not usr.authenticated():
        raise GsaError("服务端会话校验失败，请检查网络环境。")

    spd = _decrypt_spd(usr.get_session_key(), complete["spd"])
    status = complete.get("Status", {}) if isinstance(complete.get("Status"), dict) else {}
    au = status.get("au")
    hsc = status.get("hsc")
    already_sent = hsc == _HSC_CODE_ALREADY_SENT

    if au == "repair":
        secondary = None
    elif au:
        secondary = str(au)
    elif already_sent:
        secondary = "codeAlreadySent"
    else:
        secondary = None

    return spd, secondary, already_sent, bundle


def _get_trusted_phone_numbers(
    adsid: str, idms_token: str, bundle: AnisetteBundle
) -> list[dict[str, Any]]:
    try:
        resp = _gsa_http("GET", _AUTH_INFO, headers=_twofa_headers(adsid, idms_token, bundle, sms=True))
        parsed = json.loads(resp.content)
        phones = parsed.get("trustedPhoneNumbers") if isinstance(parsed, dict) else None
        if not isinstance(phones, list):
            return []
        return [
            p for p in phones if isinstance(p, dict) and isinstance(p.get("id"), int) and not isinstance(p.get("id"), bool)
        ]
    except Exception:
        return []


def _pick_phone_id(phones: list[dict[str, Any]]) -> int:
    for p in phones:
        if p.get("pushMode") == "sms":
            return int(p["id"])
    if phones:
        return int(phones[0]["id"])
    return 1


def _trigger_trusted_push(adsid: str, idms_token: str, bundle: AnisetteBundle) -> None:
    resp = _gsa_http("GET", _TRUSTED_TRIGGER, headers=_twofa_headers(adsid, idms_token, bundle, sms=False))
    if resp.status_code != 200:
        raise GsaError(f"未能推送受信任设备验证码 (HTTP {resp.status_code})，请稍后重试。")


def _trigger_sms(adsid: str, idms_token: str, bundle: AnisetteBundle, phone_id: int) -> None:
    body = json.dumps({"phoneNumber": {"id": phone_id}, "mode": "sms"}).encode("utf-8")
    resp = _gsa_http("PUT", _SMS_ENDPOINT, headers=_twofa_headers(adsid, idms_token, bundle, sms=True), data=body)
    code, msg = _json_error_info(resp)
    if resp.status_code in (200, 201, 202, 423) or code in _SMS_CODE_STILL_VALID:
        return
    if resp.status_code == 412:
        try:
            sc = json.loads(resp.content).get("securityCode", {})
            if isinstance(sc, dict) and not any(
                sc.get(f) for f in ("tooManyCodesValidated", "securityCodeLocked", "securityCodeCooldown")
            ):
                return
        except Exception:
            pass
    raise GsaError(f"发送短信验证码失败 (HTTP {resp.status_code}): {msg or '请稍后重试'}")


def _fetch_xcode_token(spd: dict[str, Any], bundle: AnisetteBundle) -> str:
    sk = spd["sk"]
    if isinstance(sk, str):
        sk = base64.b64decode(sk)
    adsid = str(spd["adsid"])
    checksum = hmac.new(sk, b"apptokens" + adsid.encode("utf-8"), hashlib.sha256)
    checksum.update(_XCODE_APP_INFO.encode("utf-8"))
    params = {
        "u": adsid,
        "app": [_XCODE_APP_INFO],
        "c": spd["c"],
        "t": spd["GsIdmsToken"],
        "checksum": checksum.digest(),
        "o": "apptokens",
    }
    resp = _gs_request(params, bundle)
    _check_status(resp)
    token_plist = _loads_plist(_decrypt_gcm(sk, resp["et"]))
    return str(token_plist["t"][_XCODE_APP_INFO]["token"])


def _build_session_result(email: str, spd: dict[str, Any], bundle: AnisetteBundle) -> AuthSessionResult:
    xcode_token = _fetch_xcode_token(spd, bundle)
    return AuthSessionResult(
        email=email,
        adsid=str(spd["adsid"]),
        xcode_gs_token=xcode_token,
        first_name=str(spd.get("fn") or ""),
        last_name=str(spd.get("ln") or ""),
    )


def begin_login(email: str, password: str) -> AuthSessionResult | TwoFactorChallenge:
    """发起登录。若无需 2FA 直接返回 AuthSessionResult；否则返回 TwoFactorChallenge。"""
    bundle = get_anisette_headers()
    spd, secondary, already_sent, bundle = _authenticate_once(email, password, bundle)
    if not secondary:
        return _build_session_result(email, spd, bundle)

    adsid = str(spd["adsid"])
    idms = str(spd["GsIdmsToken"])
    phones = _get_trusted_phone_numbers(adsid, idms, bundle)
    can_sms = len(phones) > 0
    phone_id = _pick_phone_id(phones)

    if secondary == "secondaryAuth":
        try:
            _trigger_sms(adsid, idms, bundle, phone_id)
            last_two = next((p.get("lastTwoDigits", "") for p in phones if p.get("id") == phone_id), "")
            prompt = f"请输入发送到尾号 {last_two} 手机号的短信 6 位验证码：" if last_two else "请输入短信收到的 6 位验证码："
            return TwoFactorChallenge(
                email=email,
                adsid=adsid,
                idms_token=idms,
                method="sms",
                phone_id=phone_id,
                can_use_sms=False,
                trusted_phones=phones,
                prompt=prompt,
                already_sent_code=already_sent,
            )
        except GsaError as exc:
            if not already_sent:
                raise
            return TwoFactorChallenge(
                email=email,
                adsid=adsid,
                idms_token=idms,
                method="trusteddevice",
                phone_id=phone_id,
                can_use_sms=False,
                trusted_phones=phones,
                prompt=f"{exc}\n若你的苹果设备已弹出验证码，可直接在此输入：",
                already_sent_code=True,
            )

    if secondary == "trustedDeviceSecondaryAuth" and not already_sent:
        _trigger_trusted_push(adsid, idms, get_anisette_headers())

    prompt = (
        "请输入受信任苹果设备上弹出的 6 位验证码："
        if not can_sms
        else "请输入受信任苹果设备上弹出的 6 位验证码（或点击“改发短信”）："
    )
    return TwoFactorChallenge(
        email=email,
        adsid=adsid,
        idms_token=idms,
        method="trusteddevice",
        phone_id=phone_id,
        can_use_sms=can_sms,
        trusted_phones=phones,
        prompt=prompt,
        already_sent_code=already_sent,
    )


def trigger_sms_fallback(challenge: TwoFactorChallenge) -> TwoFactorChallenge:
    """将受信任设备验证切换为短信验证码发送。"""
    bundle = get_anisette_headers()
    phones = challenge.trusted_phones or _get_trusted_phone_numbers(
        challenge.adsid, challenge.idms_token, bundle
    )
    phone_id = _pick_phone_id(phones)
    _trigger_sms(challenge.adsid, challenge.idms_token, bundle, phone_id)
    last_two = next((p.get("lastTwoDigits", "") for p in phones if p.get("id") == phone_id), "")
    prompt = f"已发送短信验证码到尾号 {last_two} 的手机号，请输入 6 位验证码：" if last_two else "已发送短信验证码，请输入 6 位验证码："
    challenge.method = "sms"
    challenge.phone_id = phone_id
    challenge.can_use_sms = False
    challenge.trusted_phones = phones
    challenge.prompt = prompt
    return challenge


def submit_2fa_code(
    challenge: TwoFactorChallenge, email: str, password: str, code: str
) -> AuthSessionResult:
    """校验 6 位 2FA 验证码，重新完成 SRP 握手并换取 Xcode Developer Token。"""
    clean_code = code.strip()
    bundle = get_anisette_headers()

    if challenge.method == "sms":
        body = json.dumps(
            {
                "phoneNumber": {"id": challenge.phone_id},
                "mode": "sms",
                "securityCode": {"code": clean_code},
            }
        ).encode("utf-8")
        resp = _gsa_http(
            "POST",
            _SMS_SUBMIT,
            headers=_twofa_headers(challenge.adsid, challenge.idms_token, bundle, sms=True),
            data=body,
        )
        if resp.status_code != 200:
            _, msg = _json_error_info(resp)
            raise GsaError(msg or "双重认证短信验证码不正确或已过期 (Bad2faCode)。")
    else:
        hdrs = _twofa_headers(challenge.adsid, challenge.idms_token, bundle, sms=False)
        hdrs["security-code"] = clean_code
        resp = _gsa_http("GET", _VALIDATE, headers=hdrs)
        if resp.status_code >= 400:
            raise GsaError(f"受信任设备验证码校验失败 (HTTP {resp.status_code})。")
        _check_status(_loads_plist(resp.content))

    bundle = get_anisette_headers()
    spd, secondary, _, bundle = _authenticate_once(email, password, bundle)
    if secondary:
        raise GsaError("验证码可能已过期，Apple 仍要求进行双重认证，请重新登录。")
    return _build_session_result(email, spd, bundle)
