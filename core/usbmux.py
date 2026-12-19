"""Windows Apple Mobile Device Service 检测与 usbmuxd 协议设备发现模块。"""

from __future__ import annotations

import plistlib
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from typing import Optional

USBMUXD_HOST = "127.0.0.1"
USBMUXD_PORT = 27015
LOCKDOWN_PORT = 62078
CREATE_NO_WINDOW = 0x08000000


@dataclass
class IosDevice:
    """表示一台通过 usbmuxd 发现的 iOS/iPadOS 设备。"""

    mux_device_id: int
    udid: str
    connection_type: str  # "USB" | "Network" | "Unknown"
    name: str = ""
    product_version: str = ""
    product_type: str = ""

    @property
    def display_name(self) -> str:
        base = self.name or _friendly_product_type(self.product_type) or "iPhone/iPad"
        conn = "USB" if self.connection_type == "USB" else ("Wi-Fi" if self.connection_type == "Network" else self.connection_type)
        ver = f" · iOS {self.product_version}" if self.product_version else ""
        return f"[{conn}] {base}{ver}"

    @property
    def short_udid(self) -> str:
        if len(self.udid) > 12:
            return f"{self.udid[:6]}…{self.udid[-4:]}"
        return self.udid


def _friendly_product_type(product_type: str) -> str:
    if product_type.startswith("iPhone"):
        return "iPhone"
    if product_type.startswith("iPad"):
        return "iPad"
    if product_type.startswith("iPod"):
        return "iPod touch"
    return product_type


def check_amds_service() -> dict:
    """查询 Windows 上 Apple Mobile Device Service 状态。

    返回 dict: {"status": "RUNNING" | "STOPPED" | "NOT_INSTALLED" | "UNKNOWN", "detail": str}
    """
    try:
        proc = subprocess.run(
            ["sc.exe", "query", "Apple Mobile Device Service"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
            timeout=5,
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        upper = out.upper()

        if "1060" in upper or "DOES NOT EXIST" in upper or "指定的服务未安装" in out:
            return {
                "status": "NOT_INSTALLED",
                "detail": "未安装 Apple Mobile Device Service，请安装官网桌面版 iTunes（非微软商店版）",
            }
        if "RUNNING" in upper:
            return {
                "status": "RUNNING",
                "detail": "Apple 移动设备驱动服务运行中",
            }
        if "STOPPED" in upper or "START_PENDING" in upper or "STOP_PENDING" in upper or "PAUSED" in upper:
            return {
                "status": "STOPPED",
                "detail": "Apple Mobile Device Service 当前未启动",
            }
        return {
            "status": "UNKNOWN",
            "detail": out.strip()[:200] or f"退出码 {proc.returncode}",
        }
    except Exception as exc:
        return {"status": "UNKNOWN", "detail": str(exc)}


def start_amds_service_elevated() -> bool:
    """通过 UAC 提权将 Apple Mobile Device Service 设为自动启动并立即启动。"""
    try:
        cmd = (
            'Start-Process -FilePath "cmd.exe" '
            '-ArgumentList \'/c sc.exe config "Apple Mobile Device Service" start= auto & net start "Apple Mobile Device Service"\' '
            "-Verb RunAs -WindowStyle Hidden -Wait"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=40,
        )
        for _ in range(10):
            if check_amds_service().get("status") == "RUNNING":
                return True
            time.sleep(0.5)
        return False
    except Exception:
        return False


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("usbmuxd 连接已关闭")
        buf.extend(chunk)
    return bytes(buf)


def _usbmux_send_plist(sock: socket.socket, payload: dict, tag: int = 1) -> dict:
    body = plistlib.dumps(payload, fmt=plistlib.FMT_XML)
    header = struct.pack("<IIII", 16 + len(body), 1, 8, tag)
    sock.sendall(header + body)

    resp_hdr = _recv_exact(sock, 16)
    length, _version, _msg_type, _resp_tag = struct.unpack("<IIII", resp_hdr)
    if length < 16 or length > 16 * 1024 * 1024:
        raise ValueError(f"异常的 usbmuxd 响应长度: {length}")
    resp_body = _recv_exact(sock, length - 16)
    parsed = plistlib.loads(resp_body)
    return parsed if isinstance(parsed, dict) else {}


def _lockdown_get_value(mux_device_id: int, timeout: float = 0.8) -> dict:
    """通过 usbmuxd Connect 连接到设备 lockdownd 读取设备名称和版本。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((USBMUXD_HOST, USBMUXD_PORT))
        connect_req = {
            "MessageType": "Connect",
            "ClientVersionString": "QuickRenew-1.0",
            "ProgName": "QuickRenew",
            "DeviceID": int(mux_device_id),
            "PortNumber": socket.htons(LOCKDOWN_PORT),
        }
        resp = _usbmux_send_plist(sock, connect_req, tag=2)
        if resp.get("MessageType") != "Result" or resp.get("Number") != 0:
            return {}

        req_body = plistlib.dumps(
            {"Label": "QuickRenew", "Request": "GetValue"},
            fmt=plistlib.FMT_XML,
        )
        sock.sendall(struct.pack(">I", len(req_body)) + req_body)

        raw_len = _recv_exact(sock, 4)
        resp_len = struct.unpack(">I", raw_len)[0]
        if resp_len == 0 or resp_len > 2 * 1024 * 1024:
            return {}
        data = _recv_exact(sock, resp_len)
        parsed = plistlib.loads(data)
        if isinstance(parsed, dict):
            val = parsed.get("Value")
            if isinstance(val, dict):
                return val
        return {}
    except Exception:
        return {}
    finally:
        try:
            sock.close()
        except Exception:
            pass


def list_connected_devices(timeout: float = 1.0, fetch_details: bool = True) -> list[IosDevice]:
    """通过 usbmuxd TCP 27015 列出当前所有已连接设备（USB 排在前面）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((USBMUXD_HOST, USBMUXD_PORT))
        resp = _usbmux_send_plist(
            sock,
            {
                "MessageType": "ListDevices",
                "ClientVersionString": "QuickRenew-1.0",
                "ProgName": "QuickRenew",
            },
            tag=1,
        )
    except Exception:
        return []
    finally:
        try:
            sock.close()
        except Exception:
            pass

    device_list = resp.get("DeviceList")
    if not isinstance(device_list, list):
        return []

    devices: list[IosDevice] = []
    for entry in device_list:
        if not isinstance(entry, dict):
            continue
        props = entry.get("Properties")
        if not isinstance(props, dict):
            continue
        mux_id = entry.get("DeviceID")
        if mux_id is None:
            mux_id = props.get("DeviceID")
        udid = str(props.get("SerialNumber") or "").strip()
        if mux_id is None or not udid:
            continue
        conn_type = str(props.get("ConnectionType") or "Unknown")

        dev = IosDevice(
            mux_device_id=int(mux_id),
            udid=udid,
            connection_type=conn_type,
        )
        if fetch_details:
            details = _lockdown_get_value(dev.mux_device_id, timeout=0.8)
            dev.name = str(details.get("DeviceName") or "").strip()
            dev.product_version = str(details.get("ProductVersion") or "").strip()
            dev.product_type = str(details.get("ProductType") or "").strip()
        devices.append(dev)

    # USB 优先，其次按 mux_device_id 升序
    devices.sort(key=lambda d: (0 if d.connection_type == "USB" else 1, d.mux_device_id))
    return devices


def resolve_live_mux_device_id(target_udid: Optional[str]) -> Optional[int]:
    """在执行签名前实时重新查询 usbmuxd，将硬件 UDID 映射为最新整数 DeviceID。"""
    devices = list_connected_devices(timeout=1.2, fetch_details=False)
    if not devices:
        return None
    if not target_udid:
        return devices[0].mux_device_id
    for dev in devices:
        if dev.udid.lower() == target_udid.lower():
            return dev.mux_device_id
    return None
