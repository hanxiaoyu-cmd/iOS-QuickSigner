"""Windows 原生 DPAPI 凭证加密保险箱（绑定当前 Windows 用户账户，磁盘绝不落明文）。"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import sys


_PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


if sys.platform == "win32":
    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL

    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL

    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


def _bytes_to_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(
        cbData=len(data),
        pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)),
    )
    return blob, buf


def protect_secret(plaintext: str) -> str:
    """使用 Windows DPAPI 加密字符串，返回 'dpapi:<base64>' 格式文本。"""
    if not plaintext:
        return ""
    if sys.platform != "win32":
        raise RuntimeError("当前平台不支持 Windows DPAPI 加密")

    raw = plaintext.encode("utf-8")
    in_blob, _keepalive = _bytes_to_blob(raw)
    out_blob = _DATA_BLOB()

    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "QuickRenewAppleID",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.GetLastError()
        raise RuntimeError(f"DPAPI 加密失败 (WinError {err})")

    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))

    return _PREFIX + base64.b64encode(encrypted).decode("ascii")


def unprotect_secret(token: str) -> str:
    """解密由 protect_secret 生成的 'dpapi:<base64>' 文本；失败或非法时安全返回空串。"""
    if not token or not isinstance(token, str) or not token.startswith(_PREFIX):
        return ""
    if sys.platform != "win32":
        return ""

    b64_part = token[len(_PREFIX) :].strip()
    if not b64_part:
        return ""

    try:
        encrypted = base64.b64decode(b64_part, validate=True)
    except Exception:
        return ""
    if not encrypted:
        return ""

    in_blob, _keepalive = _bytes_to_blob(encrypted)
    out_blob = _DATA_BLOB()

    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        return ""

    try:
        decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return decrypted.decode("utf-8")
    except Exception:
        return ""
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))
