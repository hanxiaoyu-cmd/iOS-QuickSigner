"""远程 Mac Anisette v3 客户端（多节点容灾 + 自动升级 macOS 13.6.7 客户端标识修复 -23782）。"""

from __future__ import annotations

import base64
import hashlib
import json
import locale
import os
import plistlib
import re
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import requests
import websocket

from core.apple_tls import ca_bundle
from core.paths import get_app_root, get_data_dir

PROJECT_ROOT = get_app_root()
STATE_PATH = get_data_dir() / "anisette_v3.json"

SERVERS: tuple[str, ...] = (
    "https://ani3.stikstore.app",
    "https://mac-ani.jkcoxson.com",
    "https://anisette.wedotstud.io",
)

# Apple GsService2 边缘网关会以 HTML 503 拦截 <macOS;...>，
# 只有 <Mac OS X;...> 前缀且版本号 >= 10.13 才能同时通过网关与手机号账号校验(-23782)。
NEWER_MAC_CLIENT_INFO = (
    "<MacBookPro18,3> <Mac OS X;15.1;24B83> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"
)
NEWER_MAC_USER_AGENT = "akd/1.0 CFNetwork/978.0.7 Darwin/18.7.0"

_DEFAULT_START_URL = "https://gsa.apple.com/grandslam/MidService/startMachineProvisioning"
_DEFAULT_FINISH_URL = "https://gsa.apple.com/grandslam/MidService/finishMachineProvisioning"
_BAG_URL = "https://gsa.apple.com/grandslam/GsService2/lookup"
_PLIST_PROLOG = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
    b'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
)
_APPLE_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}([_-][A-Za-z0-9]+)+$")
_MACOS_VER_RE = re.compile(r"(?:Mac OS X|macOS)[; ]+(\d+)\.(\d+)")
_WINDOWS_LOCALE_MAP = {
    "chinese (simplified)_china": "zh_CN",
    "chinese (simplified)_singapore": "zh_SG",
    "chinese (traditional)_taiwan": "zh_TW",
    "chinese (traditional)_hong kong s.a.r.": "zh_HK",
    "chinese (traditional)_hong kong sar": "zh_HK",
    "chinese_china": "zh_CN",
    "chinese_taiwan": "zh_TW",
    "english_united states": "en_US",
    "english_united kingdom": "en_GB",
}


class AnisetteError(RuntimeError):
    """Anisette v3 设备初始化或获取请求头失败。"""


@dataclass(frozen=True)
class AnisetteBundle:
    headers: dict[str, str]
    user_agent: str
    client_info: str
    server: str


@dataclass
class _State:
    server: str
    identifier: bytes
    adi_pb: Optional[bytes] = None
    force_newer_mac: bool = False

    @property
    def identifier_b64(self) -> str:
        return base64.b64encode(self.identifier).decode("ascii")

    @property
    def adi_pb_b64(self) -> str:
        return base64.b64encode(self.adi_pb or b"").decode("ascii")

    @property
    def md_lu(self) -> str:
        return hashlib.sha256(self.identifier).hexdigest()

    @property
    def device_id(self) -> str:
        return str(uuid.UUID(bytes=self.identifier))


_LOCK = threading.Lock()
_FORCE_NEWER_MAC = False
_CLIENT_INFO_CACHE: dict[str, tuple[float, str, str]] = {}


def _ascii_timezone() -> str:
    now = datetime.now().astimezone()
    name = now.tzname() or ""
    if name.isascii() and name.strip():
        return name.strip()
    offset = now.utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    hours, rem = divmod(abs(total), 3600)
    minutes = rem // 60
    return f"GMT{sign}{hours:02d}:{minutes:02d}"


def _ascii_locale() -> str:
    candidates: list[str] = []
    try:
        loc = locale.getlocale()[0]
        if loc:
            candidates.append(loc)
    except Exception:
        pass
    for c in candidates:
        if not c or not c.isascii():
            continue
        cleaned = c.strip().replace("-", "_")
        if _APPLE_LOCALE_RE.fullmatch(cleaned):
            parts = cleaned.split("_")
            if len(parts) >= 2 and len(parts[1]) == 2:
                parts[1] = parts[1].upper()
            parts[0] = parts[0].lower()
            return "_".join(parts)
        mapped = _WINDOWS_LOCALE_MAP.get(c.strip().lower())
        if mapped:
            return mapped
    return "zh_CN"


def _is_macos_older_than_10_13(client_info: str) -> bool:
    m = _MACOS_VER_RE.search(client_info or "")
    if not m:
        return False
    major, minor = int(m.group(1)), int(m.group(2))
    return (major, minor) < (10, 13)


def _loads_plist(raw: bytes) -> dict[str, Any]:
    try:
        data = plistlib.loads(raw)
    except Exception:
        data = plistlib.loads(_PLIST_PROLOG + raw)
    return data if isinstance(data, dict) else {}


def _is_apple_https_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    parsed = urlparse(url)
    return parsed.scheme == "https" and (parsed.hostname or "").endswith(".apple.com")


def _load_state() -> Optional[_State]:
    if not STATE_PATH.is_file():
        return None
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        server = str(raw.get("server") or "").rstrip("/")
        ident = base64.b64decode(raw["identifier_b64"])
        adi_pb = base64.b64decode(raw["adi_pb_b64"]) if raw.get("adi_pb_b64") else None
        force_new = bool(raw.get("force_newer_mac", False))
        if not server or len(ident) != 16:
            return None
        return _State(server=server, identifier=ident, adi_pb=adi_pb, force_newer_mac=force_new)
    except Exception:
        return None


def _save_state(state: _State) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "server": state.server,
        "identifier_b64": state.identifier_b64,
        "adi_pb_b64": state.adi_pb_b64 if state.adi_pb else "",
        "force_newer_mac": state.force_newer_mac,
    }
    STATE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def enable_newer_mac_identity() -> bool:
    """强制启用 macOS 13.6.7 客户端标识（用于规避 Apple -23782）。"""
    global _FORCE_NEWER_MAC
    with _LOCK:
        changed = not _FORCE_NEWER_MAC
        _FORCE_NEWER_MAC = True
        st = _load_state()
        if st and not st.force_newer_mac:
            st.force_newer_mac = True
            _save_state(st)
            changed = True
        return changed


def _fetch_client_info(server: str, force_newer: bool = False) -> tuple[str, str]:
    now = time.monotonic()
    if server not in _CLIENT_INFO_CACHE or (now - _CLIENT_INFO_CACHE[server][0]) >= 900.0:
        resp = requests.get(
            f"{server}/v3/client_info",
            headers={"User-Agent": "QuickRenew"},
            timeout=10,
            verify=ca_bundle(),
        )
        resp.raise_for_status()
        data = resp.json()
        ci = str(data.get("client_info") or "").strip()
        ua = str(data.get("user_agent") or "").strip()
        if not ci or not ua:
            raise AnisetteError(f"{server} 返回的 client_info 无效")
        _CLIENT_INFO_CACHE[server] = (now, ci, ua)

    # 统一规范为实测同时通过 GsService2 网关与 -23782 校验的 <Mac OS X;15.1;24B83> 组合
    return NEWER_MAC_CLIENT_INFO, NEWER_MAC_USER_AGENT


def _get_provisioning_urls(client_info: str, user_agent: str) -> tuple[str, str]:
    try:
        resp = requests.get(
            _BAG_URL,
            headers={"X-MMe-Client-Info": client_info, "User-Agent": user_agent, "Accept": "*/*"},
            timeout=15,
            verify=ca_bundle(),
        )
        bag = _loads_plist(resp.content)
        urls = bag.get("urls", bag)
        if isinstance(urls, dict):
            s = urls.get("midStartProvisioning")
            f = urls.get("midFinishProvisioning")
            if _is_apple_https_url(s) and _is_apple_https_url(f):
                return str(s), str(f)
    except Exception:
        pass
    return _DEFAULT_START_URL, _DEFAULT_FINISH_URL


def _apple_provision_post(
    url: str, body: dict[str, Any], client_info: str, user_agent: str, state: _State
) -> dict[str, Any]:
    if not _is_apple_https_url(url):
        raise AnisetteError("Apple 初始化地址校验失败")
    headers = {
        "Content-Type": "text/x-xml-plist",
        "Accept": "*/*",
        "Connection": "close",
        "User-Agent": user_agent,
        "X-MMe-Client-Info": client_info,
        "X-Apple-I-MD-LU": state.md_lu,
        "X-Mme-Device-Id": state.device_id,
    }
    with requests.Session() as sess:
        resp = sess.post(
            url,
            data=plistlib.dumps(body),
            headers=headers,
            timeout=20,
            verify=ca_bundle(),
        )
    if resp.status_code != 200:
        raise AnisetteError(f"Apple 设备初始化接口返回 HTTP {resp.status_code}")
    parsed = _loads_plist(resp.content)
    reply = parsed.get("Response", parsed)
    if not isinstance(reply, dict):
        raise AnisetteError("Apple 设备初始化返回格式异常")
    status = reply.get("Status", {})
    if isinstance(status, dict) and status.get("ec", 0) not in (0, None):
        raise AnisetteError(f"Apple 设备初始化错误 {status.get('ec')}: {status.get('em', '')}")
    return reply


def _provision(server: str, state: _State, client_info: str, user_agent: str) -> None:
    start_url, finish_url = _get_provisioning_urls(client_info, user_agent)
    ws_url = server.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/v3/provisioning_session"

    ws = websocket.create_connection(
        ws_url,
        timeout=30,
        sslopt={"ca_certs": ca_bundle()},
        header=["User-Agent: QuickRenew"],
    )
    deadline = time.monotonic() + 90.0
    try:
        while True:
            if time.monotonic() > deadline:
                raise AnisetteError("Anisette v3 设备初始化超时")
            raw_msg = ws.recv()
            if not raw_msg:
                raise AnisetteError("Anisette v3 服务提前关闭了连接")
            msg = json.loads(raw_msg)
            result = msg.get("result")

            if result == "GiveIdentifier":
                ws.send(json.dumps({"identifier": state.identifier_b64}))
            elif result == "GiveStartProvisioningData":
                reply = _apple_provision_post(
                    start_url, {"Header": {}, "Request": {}}, client_info, user_agent, state
                )
                spim = reply.get("spim")
                if not isinstance(spim, str) or not spim:
                    raise AnisetteError("Apple 未返回 spim 初始化数据")
                ws.send(json.dumps({"spim": spim}))
            elif result == "GiveEndProvisioningData":
                cpim = msg.get("cpim")
                if not isinstance(cpim, str) or not cpim:
                    raise AnisetteError("Anisette 服务未返回 cpim")
                reply = _apple_provision_post(
                    finish_url,
                    {"Header": {}, "Request": {"cpim": cpim}},
                    client_info,
                    user_agent,
                    state,
                )
                ptm = reply.get("ptm")
                tk = reply.get("tk")
                if not isinstance(ptm, str) or not isinstance(tk, str):
                    raise AnisetteError("Apple 未返回 ptm/tk 完成数据")
                ws.send(json.dumps({"ptm": ptm, "tk": tk}))
            elif result == "ProvisioningSuccess":
                adi_b64 = msg.get("adi_pb")
                if not isinstance(adi_b64, str) or not adi_b64:
                    raise AnisetteError("Anisette 服务未返回 adi_pb")
                state.adi_pb = base64.b64decode(adi_b64)
                state.server = server
                _save_state(state)
                return
            elif result in ("StartProvisioningError", "EndProvisioningError", "Timeout", "InvalidIdentifier"):
                raise AnisetteError(f"Anisette 初始化失败 ({result}): {msg.get('message', '')}")
            else:
                raise AnisetteError(f"未知的 Anisette 初始化响应: {result}")
    finally:
        try:
            ws.close()
        except Exception:
            pass


def _request_headers_from_server(server: str, state: _State) -> dict[str, str]:
    resp = requests.post(
        f"{server}/v3/get_headers",
        json={"identifier": state.identifier_b64, "adi_pb": state.adi_pb_b64},
        headers={"User-Agent": "QuickRenew"},
        timeout=20,
        verify=ca_bundle(),
    )
    resp.raise_for_status()
    data = resp.json()
    result = data.get("result")
    if result == "GetHeadersError":
        msg = str(data.get("message") or "")
        raise AnisetteError(f"GetHeadersError: {msg}")
    if result != "Headers":
        raise AnisetteError(f"Anisette get_headers 返回异常: {result}")
    return {
        "X-Apple-I-MD": str(data["X-Apple-I-MD"]),
        "X-Apple-I-MD-M": str(data["X-Apple-I-MD-M"]),
        "X-Apple-I-MD-RINFO": str(data["X-Apple-I-MD-RINFO"]),
    }


def get_anisette_headers(force_newer_mac: bool = False) -> AnisetteBundle:
    """获取一套完整的 Anisette v3 请求头（自动完成首次 Provisioning 与多节点容灾）。"""
    global _FORCE_NEWER_MAC
    with _LOCK:
        saved = _load_state()
        if saved and saved.force_newer_mac:
            _FORCE_NEWER_MAC = True
        use_newer = force_newer_mac or _FORCE_NEWER_MAC

        candidates: list[str] = []
        if saved and saved.server:
            candidates.append(saved.server)
        for s in SERVERS:
            if s not in candidates:
                candidates.append(s)

        errors: list[str] = []
        for server in candidates:
            try:
                client_info, user_agent = _fetch_client_info(server, force_newer=use_newer)
                if saved and saved.server == server and saved.adi_pb:
                    state = saved
                else:
                    state = _State(server=server, identifier=os.urandom(16), force_newer_mac=use_newer)
                    _provision(server, state, client_info, user_agent)

                try:
                    otp_headers = _request_headers_from_server(server, state)
                except AnisetteError as exc:
                    if "-45061" in str(exc):
                        _provision(server, state, client_info, user_agent)
                        otp_headers = _request_headers_from_server(server, state)
                    else:
                        raise

                full_headers = {
                    **otp_headers,
                    "X-Apple-I-Client-Time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "X-Apple-I-MD-LU": state.md_lu,
                    "X-Apple-I-SRL-NO": "0",
                    "X-Mme-Device-Id": state.device_id,
                    "X-Apple-I-TimeZone": _ascii_timezone(),
                    "X-Apple-Locale": _ascii_locale(),
                    "X-MMe-Client-Info": client_info,
                }
                return AnisetteBundle(
                    headers=full_headers,
                    user_agent=user_agent,
                    client_info=client_info,
                    server=server,
                )
            except Exception as exc:
                errors.append(f"{server}: {exc}")
                continue

        raise AnisetteError("所有 Anisette v3 验证节点均不可用：\n" + "\n".join(errors))
