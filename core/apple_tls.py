"""Apple 服务端 TLS 证书信任链（certifi 公共根 + Apple Root CA）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import certifi

from core.paths import get_app_root, get_data_dir, get_resource_path

PROJECT_ROOT = get_app_root()
APPLE_CA_PATH = get_resource_path("core", "apple_gsa_ca.pem")
TLS_DIR = get_data_dir() / "tls"
BUNDLE_PATH = TLS_DIR / "apple_ca_bundle.pem"


@lru_cache(maxsize=1)
def ca_bundle() -> str:
    """生成并缓存合并了公共根证书与 Apple GSA CA 的 PEM bundle 路径。"""
    TLS_DIR.mkdir(parents=True, exist_ok=True)
    public = Path(certifi.where()).read_bytes()
    apple = APPLE_CA_PATH.read_bytes()
    BUNDLE_PATH.write_bytes(public.rstrip() + b"\n\n" + apple.lstrip())
    return str(BUNDLE_PATH)
