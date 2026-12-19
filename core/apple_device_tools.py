"""Apple 设备 USB 硬件体检、自签槽位检测与电源控制小工具后端模块。

通过 Windows 上的 usbmuxd (127.0.0.1:27015) 与已配对的 lockdownd / diagnostics_relay /
installation_proxy 服务直接读取真实硬件信息，不依赖外部命令行工具：
- 屏幕 / 处理器 / 内存（内置 iPhone / iPad 规格库，未知机型自动回退至实测分辨率与架构）
- 固态容量与剩余可用空间（com.apple.disk_usage）
- 电池健康度、设计/实际容量、循环次数、当前电量与充电状态（AppleSmartBattery / GasGauge）
- 保修相关线索（激活状态、零售/官换/官翻版本、销售地区、序列号；官网查询仅引导用户浏览器打开）
- 免费 Apple ID 3 个自签应用槽位检测（com.apple.mobile.installation_proxy）
- 息屏锁屏 / 重启 / 关机（com.apple.mobile.diagnostics_relay）
"""

from __future__ import annotations

import os
import plistlib
import socket
import ssl
import struct
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal

from core.usbmux import (
    LOCKDOWN_PORT,
    USBMUXD_HOST,
    USBMUXD_PORT,
    _recv_exact,
    _usbmux_send_plist,
    list_connected_devices,
)

CHECK_COVERAGE_URL = "https://checkcoverage.apple.com/?locale=zh_CN"

# (marketing_name, screen_spec, cpu_spec, ram_spec)
APPLE_DEVICE_SPECS: dict[str, tuple[str, str, str, str]] = {
    # iPhone 6s / SE / 7 / 8 / X
    "iPhone8,1": ("iPhone 6s", '4.7" LCD · 1334×750 · 60Hz', "Apple A9 · 双核", "2 GB LPDDR4"),
    "iPhone8,2": ("iPhone 6s Plus", '5.5" LCD · 1920×1080 · 60Hz', "Apple A9 · 双核", "2 GB LPDDR4"),
    "iPhone8,4": ("iPhone SE (1st)", '4.0" LCD · 1136×640 · 60Hz', "Apple A9 · 双核", "2 GB LPDDR4"),
    "iPhone9,1": ("iPhone 7", '4.7" LCD · 1334×750 · 60Hz', "Apple A10 Fusion · 4核", "2 GB LPDDR4"),
    "iPhone9,3": ("iPhone 7", '4.7" LCD · 1334×750 · 60Hz', "Apple A10 Fusion · 4核", "2 GB LPDDR4"),
    "iPhone9,2": ("iPhone 7 Plus", '5.5" LCD · 1920×1080 · 60Hz', "Apple A10 Fusion · 4核", "3 GB LPDDR4"),
    "iPhone9,4": ("iPhone 7 Plus", '5.5" LCD · 1920×1080 · 60Hz', "Apple A10 Fusion · 4核", "3 GB LPDDR4"),
    "iPhone10,1": ("iPhone 8", '4.7" LCD · 1334×750 · 60Hz', "Apple A11 Bionic · 6核", "2 GB LPDDR4X"),
    "iPhone10,4": ("iPhone 8", '4.7" LCD · 1334×750 · 60Hz', "Apple A11 Bionic · 6核", "2 GB LPDDR4X"),
    "iPhone10,2": ("iPhone 8 Plus", '5.5" LCD · 1920×1080 · 60Hz', "Apple A11 Bionic · 6核", "3 GB LPDDR4X"),
    "iPhone10,5": ("iPhone 8 Plus", '5.5" LCD · 1920×1080 · 60Hz', "Apple A11 Bionic · 6核", "3 GB LPDDR4X"),
    "iPhone10,3": ("iPhone X", '5.8" OLED · 2436×1125 · 60Hz', "Apple A11 Bionic · 6核", "3 GB LPDDR4X"),
    "iPhone10,6": ("iPhone X", '5.8" OLED · 2436×1125 · 60Hz', "Apple A11 Bionic · 6核", "3 GB LPDDR4X"),
    # iPhone XS / XR / 11 / SE2
    "iPhone11,2": ("iPhone XS", '5.8" OLED · 2436×1125 · 60Hz', "Apple A12 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone11,4": ("iPhone XS Max", '6.5" OLED · 2688×1242 · 60Hz', "Apple A12 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone11,6": ("iPhone XS Max", '6.5" OLED · 2688×1242 · 60Hz', "Apple A12 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone11,8": ("iPhone XR", '6.1" LCD · 1792×828 · 60Hz', "Apple A12 Bionic · 6核", "3 GB LPDDR4X"),
    "iPhone12,1": ("iPhone 11", '6.1" LCD · 1792×828 · 60Hz', "Apple A13 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone12,3": ("iPhone 11 Pro", '5.8" OLED · 2436×1125 · 60Hz', "Apple A13 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone12,5": ("iPhone 11 Pro Max", '6.5" OLED · 2688×1242 · 60Hz', "Apple A13 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone12,8": ("iPhone SE (2nd)", '4.7" LCD · 1334×750 · 60Hz', "Apple A13 Bionic · 6核", "3 GB LPDDR4X"),
    # iPhone 12 / 13 / SE3 / 14
    "iPhone13,1": ("iPhone 12 mini", '5.4" OLED · 2340×1080 · 60Hz', "Apple A14 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone13,2": ("iPhone 12", '6.1" OLED · 2532×1170 · 60Hz', "Apple A14 Bionic · 6核", "4 GB LPDDR4X"),
    "iPhone13,3": ("iPhone 12 Pro", '6.1" OLED · 2532×1170 · 60Hz', "Apple A14 Bionic · 6核", "6 GB LPDDR4X"),
    "iPhone13,4": ("iPhone 12 Pro Max", '6.7" OLED · 2778×1284 · 60Hz', "Apple A14 Bionic · 6核", "6 GB LPDDR4X"),
    "iPhone14,2": ("iPhone 13 Pro", '6.1" OLED · 2532×1170 · 120Hz', "Apple A15 Bionic · 5核GPU", "6 GB LPDDR4X"),
    "iPhone14,3": ("iPhone 13 Pro Max", '6.7" OLED · 2778×1284 · 120Hz', "Apple A15 Bionic · 5核GPU", "6 GB LPDDR4X"),
    "iPhone14,4": ("iPhone 13 mini", '5.4" OLED · 2340×1080 · 60Hz', "Apple A15 Bionic · 4核GPU", "4 GB LPDDR4X"),
    "iPhone14,5": ("iPhone 13", '6.1" OLED · 2532×1170 · 60Hz', "Apple A15 Bionic · 4核GPU", "4 GB LPDDR4X"),
    "iPhone14,6": ("iPhone SE (3rd)", '4.7" LCD · 1334×750 · 60Hz', "Apple A15 Bionic · 4核GPU", "4 GB LPDDR4X"),
    "iPhone14,7": ("iPhone 14", '6.1" OLED · 2532×1170 · 60Hz', "Apple A15 Bionic · 5核GPU", "6 GB LPDDR4X"),
    "iPhone14,8": ("iPhone 14 Plus", '6.7" OLED · 2778×1284 · 60Hz', "Apple A15 Bionic · 5核GPU", "6 GB LPDDR4X"),
    # iPhone 14 Pro / 15
    "iPhone15,2": ("iPhone 14 Pro", '6.1" OLED · 2556×1179 · 120Hz', "Apple A16 Bionic · 5核GPU", "6 GB LPDDR5"),
    "iPhone15,3": ("iPhone 14 Pro Max", '6.7" OLED · 2796×1290 · 120Hz', "Apple A16 Bionic · 5核GPU", "6 GB LPDDR5"),
    "iPhone15,4": ("iPhone 15", '6.1" OLED · 2556×1179 · 60Hz', "Apple A16 Bionic · 5核GPU", "6 GB LPDDR5"),
    "iPhone15,5": ("iPhone 15 Plus", '6.7" OLED · 2796×1290 · 60Hz', "Apple A16 Bionic · 5核GPU", "6 GB LPDDR5"),
    "iPhone16,1": ("iPhone 15 Pro", '6.1" OLED · 2556×1179 · 120Hz', "Apple A17 Pro · 6核GPU", "8 GB LPDDR5"),
    "iPhone16,2": ("iPhone 15 Pro Max", '6.7" OLED · 2796×1290 · 120Hz', "Apple A17 Pro · 6核GPU", "8 GB LPDDR5"),
    # iPhone 16 series
    "iPhone17,1": ("iPhone 16 Pro", '6.3" OLED · 2622×1206 · 120Hz', "Apple A18 Pro · 6核GPU", "8 GB LPDDR5X"),
    "iPhone17,2": ("iPhone 16 Pro Max", '6.9" OLED · 2868×1320 · 120Hz', "Apple A18 Pro · 6核GPU", "8 GB LPDDR5X"),
    "iPhone17,3": ("iPhone 16", '6.1" OLED · 2556×1179 · 60Hz', "Apple A18 · 5核GPU", "8 GB LPDDR5X"),
    "iPhone17,4": ("iPhone 16 Plus", '6.7" OLED · 2796×1290 · 60Hz', "Apple A18 · 5核GPU", "8 GB LPDDR5X"),
    "iPhone17,5": ("iPhone 16e", '6.1" OLED · 2532×1170 · 60Hz', "Apple A18 · 4核GPU", "8 GB LPDDR5X"),
    # iPhone 17 series & iPhone Air
    "iPhone18,1": ("iPhone 17 Pro", '6.3" OLED · 2622×1206 · 120Hz', "Apple A19 Pro · 6核GPU", "12 GB LPDDR5X"),
    "iPhone18,2": ("iPhone 17 Pro Max", '6.9" OLED · 2868×1320 · 120Hz', "Apple A19 Pro · 6核GPU", "12 GB LPDDR5X"),
    "iPhone18,3": ("iPhone 17", '6.3" OLED · 2622×1206 · 120Hz', "Apple A19 · 5核GPU", "8 GB LPDDR5X"),
    "iPhone18,4": ("iPhone Air", '6.5" OLED · 2736×1260 · 120Hz', "Apple A19 Pro · 5核GPU", "12 GB LPDDR5X"),
    "iPhone18,5": ("iPhone 17e", '6.1" OLED · 2532×1170 · 60Hz', "Apple A19 · 4核GPU", "8 GB LPDDR5X"),
    # iPhone 18 series
    "iPhone19,2": ("iPhone 18 Pro", '6.3" LTPO OLED · 2622×1206 · 120Hz', "Apple A20 Pro · 7核GPU", "12 GB LPDDR5X"),
    "iPhone19,3": ("iPhone 18 Pro Max", '6.9" LTPO OLED · 2868×1320 · 120Hz', "Apple A20 Pro · 7核GPU", "12 GB LPDDR5X"),
    "iPhone19,4": ("iPhone Duo", '折叠双屏 OLED · 120Hz', "Apple A20 Pro · 7核GPU", "12 GB LPDDR5X"),
    # Major iPad models
    "iPad11,1": ("iPad mini 5", '7.9" LCD · 2048×1536 · 60Hz', "Apple A12 Bionic", "3 GB LPDDR4X"),
    "iPad11,2": ("iPad mini 5", '7.9" LCD · 2048×1536 · 60Hz', "Apple A12 Bionic", "3 GB LPDDR4X"),
    "iPad14,1": ("iPad mini 6", '8.3" LCD · 2266×1488 · 60Hz', "Apple A15 Bionic", "4 GB LPDDR4X"),
    "iPad14,2": ("iPad mini 6", '8.3" LCD · 2266×1488 · 60Hz', "Apple A15 Bionic", "4 GB LPDDR4X"),
    "iPad16,1": ("iPad mini (A17 Pro)", '8.3" LCD · 2266×1488 · 60Hz', "Apple A17 Pro", "8 GB LPDDR5"),
    "iPad16,2": ("iPad mini (A17 Pro)", '8.3" LCD · 2266×1488 · 60Hz', "Apple A17 Pro", "8 GB LPDDR5"),
    "iPad11,6": ("iPad (8th)", '10.2" LCD · 2160×1620 · 60Hz', "Apple A12 Bionic", "3 GB LPDDR4X"),
    "iPad12,1": ("iPad (9th)", '10.2" LCD · 2160×1620 · 60Hz', "Apple A13 Bionic", "3 GB LPDDR4X"),
    "iPad13,18": ("iPad (10th)", '10.9" LCD · 2360×1640 · 60Hz', "Apple A14 Bionic", "4 GB LPDDR4X"),
    "iPad15,7": ("iPad (A16)", '11.0" LCD · 2360×1640 · 60Hz', "Apple A16", "6 GB LPDDR5"),
    "iPad13,1": ("iPad Air 4", '10.9" LCD · 2360×1640 · 60Hz', "Apple A14 Bionic", "4 GB LPDDR4X"),
    "iPad13,16": ("iPad Air 5", '10.9" LCD · 2360×1640 · 60Hz', "Apple M1 · 8核", "8 GB LPDDR4X"),
    "iPad14,8": ("iPad Air 11\" (M2)", '11.0" LCD · 2360×1640 · 60Hz', "Apple M2 · 8核", "8 GB LPDDR5"),
    "iPad14,10": ("iPad Air 13\" (M2)", '13.0" LCD · 2732×2048 · 60Hz', "Apple M2 · 8核", "8 GB LPDDR5"),
    "iPad15,3": ("iPad Air 11\" (M3)", '11.0" LCD · 2360×1640 · 60Hz', "Apple M3 · 8核", "8 GB LPDDR5"),
    "iPad15,5": ("iPad Air 13\" (M3)", '13.0" LCD · 2732×2048 · 60Hz', "Apple M3 · 8核", "8 GB LPDDR5"),
    "iPad13,4": ("iPad Pro 11\" (M1)", '11.0" LCD · 2388×1668 · 120Hz', "Apple M1 · 8核", "8/16 GB LPDDR4X"),
    "iPad13,8": ("iPad Pro 12.9\" (M1)", '12.9" mini-LED · 2732×2048 · 120Hz', "Apple M1 · 8核", "8/16 GB LPDDR4X"),
    "iPad14,3": ("iPad Pro 11\" (M2)", '11.0" LCD · 2388×1668 · 120Hz', "Apple M2 · 8核", "8/16 GB LPDDR5"),
    "iPad14,5": ("iPad Pro 12.9\" (M2)", '12.9" mini-LED · 2732×2048 · 120Hz', "Apple M2 · 8核", "8/16 GB LPDDR5"),
    "iPad16,3": ("iPad Pro 11\" (M4)", '11.0" Tandem OLED · 2420×1668 · 120Hz', "Apple M4", "8/16 GB LPDDR5X"),
    "iPad16,5": ("iPad Pro 13\" (M4)", '13.0" Tandem OLED · 2752×2064 · 120Hz', "Apple M4", "8/16 GB LPDDR5X"),
}

_REGION_LABELS = {
    "CH/A": "国行",
    "ZP/A": "港版/澳版",
    "LL/A": "美版",
    "J/A": "日版",
    "KH/A": "韩版",
    "B/A": "英版",
    "C/A": "加版",
    "X/A": "澳版",
    "ZA/A": "新加坡版",
    "TA/A": "台版",
    "DN/A": "德版",
    "ZD/A": "欧版",
}

_MODEL_PREFIX_LABELS = {
    "M": "零售机",
    "N": "官换机",
    "F": "官翻机",
    "3": "演示机",
}


@dataclass
class DeviceHardwareReport:
    ok: bool
    error: str = ""
    paired: bool = False
    udid: str = ""
    device_name: str = ""
    marketing_name: str = ""
    product_type: str = ""
    os_version: str = ""
    build_version: str = ""
    screen_value: str = "--"
    screen_detail: str = ""
    cpu_value: str = "--"
    cpu_detail: str = ""
    ram_value: str = "--"
    ram_detail: str = ""
    storage_value: str = "--"
    storage_detail: str = ""
    battery_health_value: str = "--"
    battery_health_detail: str = ""
    cycle_count_value: str = "--"
    cycle_count_detail: str = ""
    warranty_value: str = "--"
    warranty_detail: str = ""
    serial_number: str = ""
    wifi_mac: str = ""
    ecid: str = ""
    model_number: str = ""
    region_info: str = ""

    def to_clipboard_text(self) -> str:
        lines = [
            f"设备：{self.device_name or self.marketing_name or 'iPhone'}（{self.marketing_name or self.product_type}）",
            f"系统：iOS {self.os_version} ({self.build_version})" if self.os_version else "系统：--",
            f"屏幕：{self.screen_value}" + (f" · {self.screen_detail}" if self.screen_detail else ""),
            f"处理器：{self.cpu_value}" + (f" · {self.cpu_detail}" if self.cpu_detail else ""),
            f"内存：{self.ram_value}" + (f" · {self.ram_detail}" if self.ram_detail else ""),
            f"固态：{self.storage_value}" + (f" · {self.storage_detail}" if self.storage_detail else ""),
            f"电池健康度：{self.battery_health_value}" + (f" · {self.battery_health_detail}" if self.battery_health_detail else ""),
            f"循环次数：{self.cycle_count_value}" + (f" · {self.cycle_count_detail}" if self.cycle_count_detail else ""),
            f"保修：{self.warranty_value}" + (f" · {self.warranty_detail}" if self.warranty_detail else ""),
        ]
        if self.serial_number:
            lines.append(f"序列号：{self.serial_number}")
        if self.udid:
            lines.append(f"UDID：{self.udid}")
        return "\n".join(lines)


@dataclass
class SideloadAppItem:
    name: str
    bundle_id: str
    version: str
    signer: str


@dataclass
class SideloadQuotaReport:
    ok: bool
    error: str = ""
    used_slots: int = 0
    max_slots: int = 3
    apps: list[SideloadAppItem] = field(default_factory=list)


def format_storage_tier(total_disk_bytes: Optional[int]) -> str:
    """将总字节数映射为常见 Apple 标称固态档位（如 256 GB / 1 TB）。"""
    if not total_disk_bytes or total_disk_bytes <= 0:
        return "--"
    gb = total_disk_bytes / 1_000_000_000.0
    tiers = [16, 32, 64, 128, 256, 512, 1024, 2048]
    for tier in tiers:
        if gb <= tier * 1.06:
            return f"{tier // 1024} TB" if tier >= 1024 else f"{tier} GB"
    return f"{round(gb)} GB"


def format_gb(byte_count: Optional[int]) -> str:
    if byte_count is None or byte_count < 0:
        return "--"
    gb = byte_count / (1024.0 ** 3)
    return f"{gb:.1f} GB" if gb < 100 else f"{gb:.0f} GB"


def compute_battery_health_pct(
    design_mah: Optional[int],
    nominal_mah: Optional[int],
    raw_max_mah: Optional[int] = None,
) -> tuple[Optional[float], Optional[int]]:
    """计算电池最大容量百分比，优先使用 NominalChargeCapacity。"""
    current_max = nominal_mah if (nominal_mah and nominal_mah > 0) else raw_max_mah
    if not design_mah or design_mah <= 0 or not current_max or current_max <= 0:
        return None, current_max
    pct = min(100.0, max(0.0, (current_max / float(design_mah)) * 100.0))
    return pct, current_max


def decode_warranty_summary(
    activation_state: str,
    model_number: str,
    region_info: str,
    serial_number: str,
) -> tuple[str, str]:
    """解析激活状态、机器类型与销售地区，组装简洁的保修信息。"""
    act = (activation_state or "").strip()
    if act.lower() == "activated":
        act_text = "已激活"
    elif act:
        act_text = "未激活"
    else:
        act_text = "待查询"

    model = (model_number or "").strip().upper()
    prefix_text = _MODEL_PREFIX_LABELS.get(model[:1], "") if model else ""
    region = (region_info or "").strip().upper()
    region_text = _REGION_LABELS.get(region, region) if region else ""

    top_parts = [p for p in [act_text, region_text] if p]
    value = " · ".join(top_parts) if top_parts else "官网核验"

    sub_parts = [p for p in [prefix_text, f"SN {serial_number}" if serial_number else ""] if p]
    detail = " · ".join(sub_parts) if sub_parts else "点击“查官网保修”核验日期"
    return value, detail


def _connect_usbmux_port(mux_device_id: int, port: int, timeout: float = 3.0) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect((USBMUXD_HOST, USBMUXD_PORT))
    port_be = ((port & 0xFF) << 8) | ((port >> 8) & 0xFF)
    resp = _usbmux_send_plist(
        sock,
        {
            "MessageType": "Connect",
            "ClientVersionString": "QuickSigner-Tools",
            "ProgName": "QuickSigner",
            "DeviceID": mux_device_id,
            "PortNumber": port_be,
        },
        tag=10,
    )
    if resp.get("Number") != 0:
        sock.close()
        raise ConnectionError(f"usbmuxd Connect 失败（code={resp.get('Number')}）")
    return sock


def _plist_rpc(sock: socket.socket, payload: dict) -> dict:
    raw = plistlib.dumps(payload, fmt=plistlib.FMT_XML)
    sock.sendall(struct.pack(">I", len(raw)) + raw)
    hdr = _recv_exact(sock, 4)
    if len(hdr) < 4:
        return {}
    length = struct.unpack(">I", hdr)[0]
    if length <= 0 or length > 32 * 1024 * 1024:
        return {}
    body = _recv_exact(sock, length)
    return plistlib.loads(body) if body else {}


def _plist_recv(sock: socket.socket) -> Optional[dict]:
    hdr = _recv_exact(sock, 4)
    if len(hdr) < 4:
        return None
    length = struct.unpack(">I", hdr)[0]
    if length <= 0 or length > 64 * 1024 * 1024:
        return None
    body = _recv_exact(sock, length)
    if len(body) < length:
        return None
    return plistlib.loads(body)


def _load_pair_record(udid: str) -> tuple[Optional[dict], str]:
    """优先从 usbmuxd ReadPairRecord 读取，失败时回退到 ProgramData/Apple/Lockdown。"""
    pair: Optional[dict] = None
    buid = ""

    try:
        sock = socket.create_connection((USBMUXD_HOST, USBMUXD_PORT), timeout=2.0)
        try:
            r_buid = _usbmux_send_plist(
                sock,
                {
                    "MessageType": "ReadBUID",
                    "ClientVersionString": "QuickSigner-Tools",
                    "ProgName": "QuickSigner",
                },
                tag=1,
            )
            buid = str(r_buid.get("BUID") or "")
        finally:
            sock.close()
    except Exception:
        pass

    try:
        sock = socket.create_connection((USBMUXD_HOST, USBMUXD_PORT), timeout=2.0)
        try:
            r_pair = _usbmux_send_plist(
                sock,
                {
                    "MessageType": "ReadPairRecord",
                    "ClientVersionString": "QuickSigner-Tools",
                    "ProgName": "QuickSigner",
                    "PairRecordID": udid,
                },
                tag=2,
            )
            data = r_pair.get("PairRecordData")
            if isinstance(data, (bytes, bytearray)):
                pair = plistlib.loads(bytes(data))
        finally:
            sock.close()
    except Exception:
        pass

    lockdown_dir = Path(os.environ.get("ALLUSERSPROFILE", r"C:\ProgramData")) / "Apple" / "Lockdown"
    if pair is None:
        p_file = lockdown_dir / f"{udid}.plist"
        if p_file.is_file():
            try:
                pair = plistlib.loads(p_file.read_bytes())
            except Exception:
                pair = None
    if not buid:
        sys_cfg = lockdown_dir / "SystemConfiguration.plist"
        if sys_cfg.is_file():
            try:
                buid = str(plistlib.loads(sys_cfg.read_bytes()).get("SystemBUID") or "")
            except Exception:
                pass
    if pair and not buid:
        buid = str(pair.get("SystemBUID") or "")
    return pair, buid


def _wrap_pair_ssl(raw_sock: socket.socket, pair: dict) -> ssl.SSLSocket:
    cert_bytes = pair["HostCertificate"].strip()
    key_bytes = pair["HostPrivateKey"].strip()
    fd, pem_path = tempfile.mkstemp(prefix="qs_pair_", suffix=".pem")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(cert_bytes + b"\n" + key_bytes + b"\n")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        try:
            ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        except ssl.SSLError:
            pass
        ctx.load_cert_chain(certfile=pem_path)
        return ctx.wrap_socket(raw_sock)
    finally:
        try:
            os.unlink(pem_path)
        except OSError:
            pass


class _LockdownSession:
    def __init__(self, mux_device_id: int, udid: str, timeout: float = 3.5):
        self.mux_device_id = mux_device_id
        self.udid = udid
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None
        self.pair: Optional[dict] = None
        self.paired = False

    def __enter__(self) -> "_LockdownSession":
        self.sock = _connect_usbmux_port(self.mux_device_id, LOCKDOWN_PORT, timeout=self.timeout)
        pair, buid = _load_pair_record(self.udid)
        if pair and pair.get("HostID") and pair.get("HostCertificate") and pair.get("HostPrivateKey"):
            try:
                resp = _plist_rpc(
                    self.sock,
                    {
                        "Request": "StartSession",
                        "Label": "QuickSigner",
                        "HostID": pair["HostID"],
                        "SystemBUID": buid,
                    },
                )
                if not resp.get("Error"):
                    if resp.get("EnableSessionSSL"):
                        self.sock = _wrap_pair_ssl(self.sock, pair)
                    self.pair = pair
                    self.paired = True
            except Exception:
                # 若配对失效，重连未加密通道以便至少读取基础名称/型号
                try:
                    self.sock.close()
                except Exception:
                    pass
                self.sock = _connect_usbmux_port(self.mux_device_id, LOCKDOWN_PORT, timeout=self.timeout)
        return self

    def __exit__(self, *_exc) -> None:
        if self.sock is not None:
            try:
                _plist_rpc(self.sock, {"Request": "Goodbye", "Label": "QuickSigner"})
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def get_value(self, domain: Optional[str] = None, key: Optional[str] = None):
        if self.sock is None:
            return None
        req: dict = {"Request": "GetValue", "Label": "QuickSigner"}
        if domain:
            req["Domain"] = domain
        if key:
            req["Key"] = key
        try:
            resp = _plist_rpc(self.sock, req)
            return resp.get("Value")
        except Exception:
            return None

    def start_service(self, service_name: str) -> Optional[socket.socket]:
        if self.sock is None or not self.paired or not self.pair:
            return None
        try:
            resp = _plist_rpc(
                self.sock,
                {"Request": "StartService", "Service": service_name, "Label": "QuickSigner"},
            )
            port = resp.get("Port")
            if not port or resp.get("Error"):
                return None
            svc_sock = _connect_usbmux_port(self.mux_device_id, int(port), timeout=max(3.5, self.timeout))
            if resp.get("EnableServiceSSL"):
                svc_sock = _wrap_pair_ssl(svc_sock, self.pair)
            return svc_sock
        except Exception:
            return None


def _resolve_target_device(target_udid: Optional[str]):
    devices = list_connected_devices(timeout=1.2, fetch_details=False)
    if not devices:
        return None
    if not target_udid:
        return devices[0]
    for d in devices:
        if d.udid.lower() == target_udid.lower():
            return d
    return None


def _query_diagnostics_battery_and_gestalt(session: _LockdownSession) -> tuple[dict, dict]:
    """从 com.apple.mobile.diagnostics_relay 读取电池 IORegistry 与可选 MobileGestalt。"""
    bat: dict = {}
    gestalt: dict = {}
    svc = session.start_service("com.apple.mobile.diagnostics_relay")
    if svc is None:
        return bat, gestalt
    try:
        try:
            r = _plist_rpc(
                svc, {"Request": "IORegistry", "EntryClass": "AppleSmartBattery", "Label": "QuickSigner"}
            )
            ioreg = r.get("Diagnostics", {}).get("IORegistry")
            if isinstance(ioreg, dict):
                bat = ioreg
        except Exception:
            pass

        if not bat:
            try:
                r = _plist_rpc(svc, {"Request": "GasGauge", "Label": "QuickSigner"})
                gg = r.get("Diagnostics", {}).get("GasGauge")
                if isinstance(gg, dict):
                    bat = gg
            except Exception:
                pass

        try:
            r = _plist_rpc(
                svc,
                {
                    "Request": "MobileGestalt",
                    "MobileGestaltKeys": ["DeviceMemorySize", "marketing-name", "ArtworkDeviceSubType"],
                    "Label": "QuickSigner",
                },
            )
            mg = r.get("Diagnostics", {}).get("MobileGestalt")
            if isinstance(mg, dict):
                gestalt = mg
        except Exception:
            pass
    finally:
        try:
            _plist_rpc(svc, {"Request": "Goodbye", "Label": "QuickSigner"})
        except Exception:
            pass
        try:
            svc.close()
        except Exception:
            pass
    return bat, gestalt


def _as_int(val) -> Optional[int]:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return int(val)
    return None


def fetch_device_hardware_report(target_udid: Optional[str] = None) -> DeviceHardwareReport:
    """采集当前连接 iPhone/iPad 的完整硬件、电池与保修线索报告。"""
    dev = _resolve_target_device(target_udid)
    if dev is None:
        return DeviceHardwareReport(ok=False, error="未检测到已连接的 iPhone，请插紧 USB 并点“信任此电脑”。")

    try:
        with _LockdownSession(dev.mux_device_id, dev.udid, timeout=3.5) as session:
            root = session.get_value() or {}
            if not isinstance(root, dict):
                root = {}

            disk = session.get_value("com.apple.disk_usage") if session.paired else {}
            bat_basic = session.get_value("com.apple.mobile.battery") if session.paired else {}
            itunes = session.get_value("com.apple.mobile.iTunes") if session.paired else {}
            disk = disk if isinstance(disk, dict) else {}
            bat_basic = bat_basic if isinstance(bat_basic, dict) else {}
            itunes = itunes if isinstance(itunes, dict) else {}

            bat_diag, gestalt = _query_diagnostics_battery_and_gestalt(session) if session.paired else ({}, {})

            product_type = str(root.get("ProductType") or "")
            os_version = str(root.get("ProductVersion") or "")
            build_version = str(root.get("BuildVersion") or "")
            device_name = str(root.get("DeviceName") or "")
            hw_model = str(root.get("HardwareModel") or "")
            cpu_arch = str(root.get("CPUArchitecture") or "")
            model_number = str(root.get("ModelNumber") or "")
            region_info = str(root.get("RegionInfo") or "")
            serial_number = str(root.get("SerialNumber") or "")
            activation_state = str(root.get("ActivationState") or "")
            wifi_mac = str(root.get("WiFiAddress") or (session.pair or {}).get("WiFiMACAddress") or "")
            ecid_raw = root.get("UniqueChipID")
            ecid = f"0x{int(ecid_raw):X}" if isinstance(ecid_raw, int) else ""

            spec = APPLE_DEVICE_SPECS.get(product_type)
            if spec:
                marketing_name, screen_raw, cpu_val, ram_val = spec
                # 拆分屏幕规格以防窄卡截断：如 '6.3" OLED · 2622×1206 · 120Hz' -> '6.3" OLED · 120Hz' + '2622×1206'
                s_parts = [p.strip() for p in screen_raw.split("·") if p.strip()]
                if len(s_parts) == 3:
                    screen_val = f"{s_parts[0]} · {s_parts[2]}"
                    screen_sub = s_parts[1]
                else:
                    screen_val = screen_raw
                    screen_sub = "原生规格库"
                cpu_sub = cpu_arch.upper() if cpu_arch else hw_model
                ram_sub = f"机型：{product_type}"
            else:
                marketing_name = str(gestalt.get("marketing-name") or product_type or "Apple 设备")
                sw = _as_int(itunes.get("ScreenWidth"))
                sh = _as_int(itunes.get("ScreenHeight"))
                sc = itunes.get("ScreenScaleFactor")
                if sw and sh:
                    screen_val = f"{sh}×{sw} px"
                    screen_sub = f"@{sc}x · 实测分辨率" if sc else "实测分辨率"
                else:
                    screen_val = "待配对读取" if not session.paired else "未知分辨率"
                    screen_sub = product_type
                cpu_val = cpu_arch.upper() if cpu_arch else (hw_model or "Apple Silicon")
                cpu_sub = hw_model if cpu_arch else ""
                mem_bytes = _as_int(gestalt.get("DeviceMemorySize"))
                if mem_bytes and mem_bytes > 0:
                    ram_val = f"{round(mem_bytes / (1024 ** 3))} GB"
                    ram_sub = "实测容量"
                else:
                    ram_val = "需配对/新机型"
                    ram_sub = product_type

            # 固态容量
            total_disk = _as_int(disk.get("TotalDiskCapacity"))
            avail_data = _as_int(disk.get("TotalDataAvailable"))
            if total_disk:
                storage_val = format_storage_tier(total_disk)
                storage_sub = f"可用 {format_gb(avail_data)}" if avail_data is not None else "已读取总容量"
            else:
                storage_val = "待信任读取" if not session.paired else "--"
                storage_sub = "解锁手机并信任此电脑" if not session.paired else "未返回磁盘域"

            # 电池健康度 & 循环次数
            design_mah = _as_int(bat_diag.get("DesignCapacity"))
            nominal_mah = _as_int(bat_diag.get("NominalChargeCapacity"))
            raw_max_mah = _as_int(bat_diag.get("AppleRawMaxCapacity"))
            cycle_count = _as_int(bat_diag.get("CycleCount"))
            cur_pct = _as_int(bat_basic.get("BatteryCurrentCapacity"))
            if cur_pct is None:
                cur_pct = _as_int(bat_diag.get("CurrentCapacity"))
            is_charging = bat_basic.get("BatteryIsCharging")
            if is_charging is None:
                is_charging = bat_diag.get("IsCharging")
            ext_connected = bat_basic.get("ExternalChargeCapable")
            if ext_connected is None:
                ext_connected = bat_diag.get("ExternalConnected")

            health_pct, cur_max_mah = compute_battery_health_pct(design_mah, nominal_mah, raw_max_mah)
            if health_pct is not None:
                health_val = f"{health_pct:.1f}%"
                health_sub = f"{cur_max_mah} / {design_mah} mAh"
            elif bat_diag.get("FullChargeCapacity") is not None:
                health_val = f"{bat_diag.get('FullChargeCapacity')}%"
                health_sub = "GasGauge 读数"
            elif cur_pct is not None:
                health_val = "待诊断读取"
                health_sub = f"当前电量 {cur_pct}%"
            else:
                health_val = "待信任读取" if not session.paired else "--"
                health_sub = "解锁手机并信任此电脑" if not session.paired else "设备未开放诊断数据"

            charge_text = "充电中" if is_charging else ("已接电源" if ext_connected else "未充电")
            if cycle_count is not None:
                cycle_val = f"{cycle_count} 次"
                cycle_sub = f"当前 {cur_pct}% · {charge_text}" if cur_pct is not None else charge_text
            elif cur_pct is not None:
                cycle_val = "--"
                cycle_sub = f"当前 {cur_pct}% · {charge_text}"
            else:
                cycle_val = "待信任读取" if not session.paired else "--"
                cycle_sub = "解锁手机并信任此电脑" if not session.paired else "未返回循环次数"

            warranty_val, warranty_sub = decode_warranty_summary(
                activation_state, model_number, region_info, serial_number
            )
            if not session.paired and not serial_number:
                warranty_val = "待信任读取"
                warranty_sub = "点“查官网保修”可手动输入查询"

            return DeviceHardwareReport(
                ok=True,
                paired=session.paired,
                udid=dev.udid,
                device_name=device_name,
                marketing_name=marketing_name,
                product_type=product_type,
                os_version=os_version,
                build_version=build_version,
                screen_value=screen_val,
                screen_detail=screen_sub,
                cpu_value=cpu_val,
                cpu_detail=cpu_sub,
                ram_value=ram_val,
                ram_detail=ram_sub,
                storage_value=storage_val,
                storage_detail=storage_sub,
                battery_health_value=health_val,
                battery_health_detail=health_sub,
                cycle_count_value=cycle_val,
                cycle_count_detail=cycle_sub,
                warranty_value=warranty_val,
                warranty_detail=warranty_sub,
                serial_number=serial_number,
                wifi_mac=wifi_mac,
                ecid=ecid,
                model_number=model_number,
                region_info=region_info,
            )
    except Exception as exc:
        return DeviceHardwareReport(ok=False, udid=dev.udid, error=f"读取设备信息失败：{exc}")


def fetch_sideload_quota_report(target_udid: Optional[str] = None) -> SideloadQuotaReport:
    """扫描已连接设备上通过个人/开发证书侧载安装的应用数量（免费账号上限 3 个）。"""
    dev = _resolve_target_device(target_udid)
    if dev is None:
        return SideloadQuotaReport(ok=False, error="未检测到已连接的 iPhone。")

    try:
        with _LockdownSession(dev.mux_device_id, dev.udid, timeout=5.0) as session:
            if not session.paired:
                return SideloadQuotaReport(ok=False, error="设备尚未信任此电脑，请先解锁手机点击“信任”。")
            svc = session.start_service("com.apple.mobile.installation_proxy")
            if svc is None:
                return SideloadQuotaReport(ok=False, error="无法连接 installation_proxy 服务。")
            apps: list[SideloadAppItem] = []
            try:
                raw = plistlib.dumps(
                    {
                        "Command": "Browse",
                        "ClientOptions": {
                            "ApplicationType": "User",
                            "ReturnAttributes": [
                                "CFBundleIdentifier",
                                "CFBundleDisplayName",
                                "CFBundleName",
                                "CFBundleShortVersionString",
                                "SignerIdentity",
                                "ProfileValidated",
                            ],
                        },
                    },
                    fmt=plistlib.FMT_XML,
                )
                svc.sendall(struct.pack(">I", len(raw)) + raw)
                while True:
                    msg = _plist_recv(svc)
                    if not msg:
                        break
                    if msg.get("Error"):
                        return SideloadQuotaReport(ok=False, error=str(msg.get("Error")))
                    for item in msg.get("CurrentList") or []:
                        if not isinstance(item, dict):
                            continue
                        signer = str(item.get("SignerIdentity") or "")
                        prof_ok = bool(item.get("ProfileValidated"))
                        signer_low = signer.lower()
                        is_sideload = prof_ok or (
                            "apple development" in signer_low
                            or "iphone developer" in signer_low
                            or "iphone distribution" in signer_low
                        )
                        if not is_sideload:
                            continue
                        name = str(
                            item.get("CFBundleDisplayName")
                            or item.get("CFBundleName")
                            or item.get("CFBundleIdentifier")
                            or "未命名应用"
                        )
                        apps.append(
                            SideloadAppItem(
                                name=name,
                                bundle_id=str(item.get("CFBundleIdentifier") or ""),
                                version=str(item.get("CFBundleShortVersionString") or ""),
                                signer=signer,
                            )
                        )
                    if msg.get("Status") == "Complete":
                        break
            finally:
                try:
                    svc.close()
                except Exception:
                    pass
            apps.sort(key=lambda a: a.name.lower())
            return SideloadQuotaReport(ok=True, used_slots=len(apps), max_slots=3, apps=apps)
    except Exception as exc:
        return SideloadQuotaReport(ok=False, error=f"检测自签应用失败：{exc}")


def execute_device_power_action(target_udid: Optional[str], action: str) -> tuple[bool, str]:
    """通过 diagnostics_relay 执行 Sleep / Restart / Shutdown。"""
    action_map = {"sleep": ("Sleep", "已发送锁屏息屏指令。"), "restart": ("Restart", "已发送重启指令。"), "shutdown": ("Shutdown", "已发送关机指令。")}
    if action not in action_map:
        return False, "未知的电源操作。"
    req_name, ok_msg = action_map[action]
    dev = _resolve_target_device(target_udid)
    if dev is None:
        return False, "未检测到已连接的 iPhone。"
    try:
        with _LockdownSession(dev.mux_device_id, dev.udid, timeout=4.0) as session:
            if not session.paired:
                return False, "设备尚未信任此电脑，无法执行该操作。"
            svc = session.start_service("com.apple.mobile.diagnostics_relay")
            if svc is None:
                return False, "无法连接设备诊断服务。"
            try:
                resp = _plist_rpc(svc, {"Request": req_name, "Label": "QuickSigner"})
                status = str(resp.get("Status") or "")
                if status and status.lower() != "success":
                    return False, f"设备拒绝指令（{status}）。"
                return True, ok_msg
            finally:
                try:
                    svc.close()
                except Exception:
                    pass
    except Exception as exc:
        return False, f"发送指令失败：{exc}"


class DeviceReportWorker(QThread):
    finished_signal = Signal(object)

    def __init__(self, target_udid: Optional[str] = None, parent=None):
        super().__init__(parent)
        self._target_udid = target_udid

    def run(self) -> None:
        self.finished_signal.emit(fetch_device_hardware_report(self._target_udid))


class SideloadScanWorker(QThread):
    finished_signal = Signal(object)

    def __init__(self, target_udid: Optional[str] = None, parent=None):
        super().__init__(parent)
        self._target_udid = target_udid

    def run(self) -> None:
        self.finished_signal.emit(fetch_sideload_quota_report(self._target_udid))


class DevicePowerWorker(QThread):
    finished_signal = Signal(bool, str)

    def __init__(self, target_udid: Optional[str], action: str, parent=None):
        super().__init__(parent)
        self._target_udid = target_udid
        self._action = action

    def run(self) -> None:
        ok, msg = execute_device_power_action(self._target_udid, self._action)
        self.finished_signal.emit(ok, msg)
