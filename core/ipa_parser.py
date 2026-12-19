"""IPA 元数据解析与 Apple CgBI PNG 图标解码模块。"""

from __future__ import annotations

import io
import os
import plistlib
import re
import struct
import zlib
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from PIL import Image


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass
class IpaInfo:
    ipa_path: str
    app_name: str
    version: str
    build: str
    bundle_id: str
    min_os_version: str
    file_size: int
    icon_png_bytes: Optional[bytes] = None
    embedded_team_id: Optional[str] = None
    embedded_expiry_iso: Optional[str] = None
    embedded_profile_name: Optional[str] = None
    app_bundle_dir: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def file_size_text(self) -> str:
        size = float(self.file_size)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024.0 or unit == "GB":
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
            size /= 1024.0
        return f"{self.file_size} B"

    @property
    def version_text(self) -> str:
        if self.version and self.build and self.build != self.version:
            return f"{self.version} ({self.build})"
        return self.version or self.build or "未知版本"


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter_scanlines(raw: bytes, width: int, height: int, bpp: int) -> bytearray:
    stride = width * bpp
    expected_len = height * (1 + stride)
    if len(raw) < expected_len:
        raise ValueError(f"解压后的像素数据长度不足: {len(raw)} < {expected_len}")

    out = bytearray(height * stride)
    pos = 0
    for y in range(height):
        ftype = raw[pos]
        pos += 1
        row_start = y * stride
        prev_start = (y - 1) * stride
        for x in range(stride):
            val = raw[pos + x]
            left = out[row_start + x - bpp] if x >= bpp else 0
            up = out[prev_start + x] if y > 0 else 0
            up_left = out[prev_start + x - bpp] if (y > 0 and x >= bpp) else 0

            if ftype == 0:  # None
                recon = val
            elif ftype == 1:  # Sub
                recon = (val + left) & 0xFF
            elif ftype == 2:  # Up
                recon = (val + up) & 0xFF
            elif ftype == 3:  # Average
                recon = (val + ((left + up) >> 1)) & 0xFF
            elif ftype == 4:  # Paeth
                recon = (val + _paeth_predictor(left, up, up_left)) & 0xFF
            else:
                raise ValueError(f"不支持的 PNG 滤波类型: {ftype}")

            out[row_start + x] = recon
        pos += stride
    return out


def decode_cgbi_png(data: bytes) -> bytes:
    """将 Apple 专有 CgBI 格式 PNG 转换为标准 RGBA/RGB PNG 字节流。

    若输入已是标准 PNG（不含 CgBI chunk），则原样返回。
    """
    if not data or len(data) < 8 or not data.startswith(PNG_SIGNATURE):
        return data

    offset = 8
    has_cgbi = False
    ihdr_data: Optional[bytes] = None
    idat_parts: list[bytes] = []

    while offset + 8 <= len(data):
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        chunk_type = data[offset + 4 : offset + 8]
        chunk_start = offset + 8
        chunk_end = chunk_start + length
        if chunk_end + 4 > len(data):
            break
        chunk_payload = data[chunk_start:chunk_end]
        offset = chunk_end + 4

        if chunk_type == b"CgBI":
            has_cgbi = True
        elif chunk_type == b"IHDR":
            ihdr_data = chunk_payload
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk_payload)
        elif chunk_type == b"IEND":
            break

    if not has_cgbi:
        return data

    if ihdr_data is None or len(ihdr_data) < 13 or not idat_parts:
        raise ValueError("CgBI PNG 缺少必要的 IHDR 或 IDAT 数据块")

    width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
        ">IIBBBBB", ihdr_data[:13]
    )
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"不支持的 CgBI 像素格式: bit_depth={bit_depth}, color_type={color_type}")
    if compression != 0 or filter_method != 0 or interlace != 0:
        raise ValueError("不支持的 CgBI 压缩/交错选项")

    # CgBI 使用无 zlib 头尾的原始 deflate 流 (-15)
    decompressor = zlib.decompressobj(-15)
    raw = decompressor.decompress(b"".join(idat_parts)) + decompressor.flush()

    bpp = 4 if color_type == 6 else 3
    pixels = _unfilter_scanlines(raw, width, height, bpp)

    if color_type == 6:
        # CgBI 存储为 BGRA 预乘 Alpha，需交换 R/B 并还原非预乘颜色
        for i in range(0, len(pixels), 4):
            b = pixels[i]
            g = pixels[i + 1]
            r = pixels[i + 2]
            a = pixels[i + 3]
            if 0 < a < 255:
                r = min(255, int(round(r * 255.0 / a)))
                g = min(255, int(round(g * 255.0 / a)))
                b = min(255, int(round(b * 255.0 / a)))
            pixels[i] = r
            pixels[i + 1] = g
            pixels[i + 2] = b
            pixels[i + 3] = a
        img = Image.frombytes("RGBA", (width, height), bytes(pixels))
    else:
        # RGB 中也可能被交换为 BGR
        for i in range(0, len(pixels), 3):
            b = pixels[i]
            r = pixels[i + 2]
            pixels[i] = r
            pixels[i + 2] = b
        img = Image.frombytes("RGB", (width, height), bytes(pixels)).convert("RGBA")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _find_main_info_plist(zf: zipfile.ZipFile) -> tuple[str, str]:
    """返回 (app_dir_prefix, info_plist_member_name)。"""
    candidates: list[tuple[str, str]] = []
    for name in zf.namelist():
        norm = name.replace("\\", "/")
        if norm.startswith("__MACOSX/"):
            continue
        parts = norm.split("/")
        if len(parts) == 3 and parts[0] == "Payload" and parts[1].endswith(".app") and parts[2] == "Info.plist":
            candidates.append((f"{parts[0]}/{parts[1]}/", name))

    if not candidates:
        raise ValueError("未在 IPA 中找到 Payload/*.app/Info.plist，请确认这是一个有效的 iOS 应用包")

    return candidates[0]


def _parse_embedded_mobileprovision(data: bytes) -> dict:
    """从 CMS 签名的 embedded.mobileprovision 中提取 plist 字典。"""
    start = data.find(b"<?xml")
    if start == -1:
        start = data.find(b"<plist")
    end = data.find(b"</plist>")
    if start == -1 or end == -1 or end <= start:
        return {}
    xml_bytes = data[start : end + len(b"</plist>")]
    try:
        parsed = plistlib.loads(xml_bytes)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _collect_icon_prefixes(info: dict) -> list[str]:
    prefixes: list[str] = []

    for icons_key in ("CFBundleIcons", "CFBundleIcons~ipad"):
        icons_dict = info.get(icons_key)
        if isinstance(icons_dict, dict):
            primary = icons_dict.get("CFBundlePrimaryIcon")
            if isinstance(primary, dict):
                files = primary.get("CFBundleIconFiles")
                if isinstance(files, list):
                    for item in files:
                        if isinstance(item, str) and item.strip():
                            prefixes.append(item.strip())

    legacy_files = info.get("CFBundleIconFiles")
    if isinstance(legacy_files, list):
        for item in legacy_files:
            if isinstance(item, str) and item.strip():
                prefixes.append(item.strip())

    single_icon = info.get("CFBundleIconFile")
    if isinstance(single_icon, str) and single_icon.strip():
        prefixes.append(single_icon.strip())

    # 去重保持顺序
    seen: set[str] = set()
    result: list[str] = []
    for p in prefixes:
        if p not in seen:
            seen.add(p)
            result.append(p)
    return result


def _score_icon_name(filename: str) -> tuple[int, int]:
    """根据分辨率关键词和像素倍率打分，越大越优先。"""
    lower = filename.lower()
    dim_match = re.findall(r"(\d{2,4})x(\d{2,4})", lower)
    max_dim = max((max(int(a), int(b)) for a, b in dim_match), default=0)
    scale = 1
    if "@3x" in lower:
        scale = 3
    elif "@2x" in lower:
        scale = 2
    return (max_dim * scale, scale)


def _extract_nested_fallback_icon(zf: zipfile.ZipFile, app_dir: str) -> Optional[bytes]:
    """当图标被编译进 Assets.car 时，尝试从包内子目录（如 Flutter assets）提取图标。"""
    nested_pngs: list[str] = []
    for name in zf.namelist():
        norm = name.replace("\\", "/")
        if norm.startswith("__MACOSX/"):
            continue
        if norm.startswith(app_dir) and norm.lower().endswith(".png"):
            nested_pngs.append(name)

    if not nested_pngs:
        return None

    # 1) 优先查找同尺寸正方形 ic_background.png + ic_foreground.png 合成图标
    by_basename: dict[str, list[str]] = {}
    for member in nested_pngs:
        bname = member.replace("\\", "/").rsplit("/", 1)[-1].lower()
        by_basename.setdefault(bname, []).append(member)

    if "ic_background.png" in by_basename and "ic_foreground.png" in by_basename:
        for bg_member in by_basename["ic_background.png"]:
            bg_dir = bg_member.replace("\\", "/").rsplit("/", 1)[0]
            fg_member = next(
                (m for m in by_basename["ic_foreground.png"] if m.replace("\\", "/").rsplit("/", 1)[0] == bg_dir),
                by_basename["ic_foreground.png"][0],
            )
            try:
                bg_bytes = decode_cgbi_png(zf.read(bg_member))
                fg_bytes = decode_cgbi_png(zf.read(fg_member))
                with Image.open(io.BytesIO(bg_bytes)) as bg_im, Image.open(io.BytesIO(fg_bytes)) as fg_im:
                    bg_rgba = bg_im.convert("RGBA")
                    fg_rgba = fg_im.convert("RGBA")
                    if bg_rgba.width == bg_rgba.height and bg_rgba.size == fg_rgba.size and bg_rgba.width >= 48:
                        composed = Image.alpha_composite(bg_rgba, fg_rgba)
                        composed = composed.resize((256, 256), Image.Resampling.LANCZOS)
                        buf = io.BytesIO()
                        composed.save(buf, format="PNG")
                        return buf.getvalue()
            except Exception:
                continue

    # 2) 回退查找常见正方形 logo/icon 文件名
    fallback_names = ("logo.png", "app_icon.png", "appicon.png", "icon.png", "ic_launcher.png")
    for fname in fallback_names:
        for member in by_basename.get(fname, []):
            try:
                decoded = decode_cgbi_png(zf.read(member))
                with Image.open(io.BytesIO(decoded)) as im:
                    im.load()
                    if im.width == im.height and 48 <= im.width <= 1024:
                        rgba = im.convert("RGBA")
                        if rgba.width > 256:
                            rgba = rgba.resize((256, 256), Image.Resampling.LANCZOS)
                        buf = io.BytesIO()
                        rgba.save(buf, format="PNG")
                        return buf.getvalue()
            except Exception:
                continue
    return None


def _extract_best_icon(zf: zipfile.ZipFile, app_dir: str, info: dict) -> Optional[bytes]:
    app_files: list[str] = []
    for name in zf.namelist():
        norm = name.replace("\\", "/")
        if not norm.startswith(app_dir) or not norm.lower().endswith(".png"):
            continue
        rel = norm[len(app_dir) :]
        if "/" in rel:
            continue
        app_files.append(name)

    if app_files:
        prefixes = _collect_icon_prefixes(info)
        matched: list[str] = []

        if prefixes:
            for member in app_files:
                fname = member.replace("\\", "/").rsplit("/", 1)[-1]
                fname_lower = fname.lower()
                for prefix in prefixes:
                    p_clean = prefix.lower()
                    if p_clean.endswith(".png"):
                        p_clean = p_clean[:-4]
                    if fname_lower == f"{p_clean}.png" or fname_lower.startswith(p_clean):
                        matched.append(member)
                        break

        if not matched:
            for member in app_files:
                fname_lower = member.replace("\\", "/").rsplit("/", 1)[-1].lower()
                if fname_lower.startswith(("appicon", "icon", "fricon")):
                    matched.append(member)

        if matched:
            # 去重后按尺寸打分并辅以文件大小作为最终排序
            unique_matched = list(dict.fromkeys(matched))
            unique_matched.sort(
                key=lambda m: (_score_icon_name(m.rsplit("/", 1)[-1]), zf.getinfo(m).file_size),
                reverse=True,
            )

            for member in unique_matched[:5]:
                try:
                    raw_png = zf.read(member)
                    decoded = decode_cgbi_png(raw_png)
                    # 验证 Pillow 可正常打开
                    with Image.open(io.BytesIO(decoded)) as im:
                        im.load()
                    return decoded
                except Exception:
                    continue

    return _extract_nested_fallback_icon(zf, app_dir)


def parse_ipa(ipa_path: str | Path) -> IpaInfo:
    """解析 IPA 文件，返回元数据、内嵌描述文件信息和已解码的应用图标。"""
    path = Path(ipa_path)
    if not path.is_file():
        raise FileNotFoundError(f"找不到 IPA 文件: {path}")
    if not zipfile.is_zipfile(path):
        raise ValueError(f"文件不是有效的 ZIP/IPA 压缩包: {path.name}")

    file_size = os.path.getsize(path)
    warnings: list[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        app_dir, info_plist_member = _find_main_info_plist(zf)
        info_bytes = zf.read(info_plist_member)
        info = plistlib.loads(info_bytes)
        if not isinstance(info, dict):
            raise ValueError("Info.plist 内容格式异常")

        app_name = (
            info.get("CFBundleDisplayName")
            or info.get("CFBundleName")
            or info.get("CFBundleExecutable")
            or path.stem
        )
        bundle_id = str(info.get("CFBundleIdentifier") or "").strip()
        version = str(info.get("CFBundleShortVersionString") or "").strip()
        build = str(info.get("CFBundleVersion") or "").strip()
        min_os_version = str(info.get("MinimumOSVersion") or "").strip()

        if not bundle_id:
            warnings.append("未能读取到 CFBundleIdentifier，签名时可能需要在高级选项中手动指定")

        icon_bytes = _extract_best_icon(zf, app_dir, info)

        embedded_team_id: Optional[str] = None
        embedded_expiry_iso: Optional[str] = None
        embedded_profile_name: Optional[str] = None

        prov_member = f"{app_dir}embedded.mobileprovision"
        matched_prov = None
        for member in zf.namelist():
            if member.replace("\\", "/") == prov_member:
                matched_prov = member
                break

        if matched_prov:
            try:
                prov = _parse_embedded_mobileprovision(zf.read(matched_prov))
                team_ids = prov.get("TeamIdentifier")
                if isinstance(team_ids, list) and team_ids:
                    embedded_team_id = str(team_ids[0])
                expiry = prov.get("ExpirationDate")
                if isinstance(expiry, datetime):
                    if expiry.tzinfo is None:
                        expiry = expiry.replace(tzinfo=timezone.utc)
                    embedded_expiry_iso = expiry.astimezone(timezone.utc).isoformat()
                profile_name = prov.get("Name")
                if isinstance(profile_name, str) and profile_name.strip():
                    embedded_profile_name = profile_name.strip()
            except Exception:
                warnings.append("内嵌的 embedded.mobileprovision 解析失败，续签时将重新生成")

    return IpaInfo(
        ipa_path=str(path.resolve()),
        app_name=str(app_name).strip(),
        version=version,
        build=build,
        bundle_id=bundle_id,
        min_os_version=min_os_version,
        file_size=file_size,
        icon_png_bytes=icon_bytes,
        embedded_team_id=embedded_team_id,
        embedded_expiry_iso=embedded_expiry_iso,
        embedded_profile_name=embedded_profile_name,
        app_bundle_dir=app_dir,
        warnings=warnings,
    )
