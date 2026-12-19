"""统一运行路径管理：兼容源码运行与 PyInstaller 打包后的只读资源 / 可写数据目录分离。"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_app_root() -> Path:
    """返回持久化目录根路径（打包后为 exe 所在目录，源码运行时为项目根目录）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bundle_root() -> Path:
    """返回只读内置资源根路径（打包后为 sys._MEIPASS，源码运行时为项目根目录）。"""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """返回本地可写数据目录（账号凭证、证书缓存、历史记录、TLS bundle 等）。"""
    return get_app_root() / "data"


def get_resource_path(*parts: str) -> Path:
    """优先从只读内置资源目录定位资源文件，缺失时回退到应用根目录。"""
    bundled = get_bundle_root().joinpath(*parts)
    if bundled.exists():
        return bundled
    return get_app_root().joinpath(*parts)
