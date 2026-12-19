"""PyInstaller Windows x64 免安装封装构建脚本。

用法：
    python packaging/build_release.py
输出：
    dist/iOS极速签发助手/iOS极速签发助手.exe
    dist/iOS-QuickSigner-v1.0.0-Windows-x64.zip
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

APP_NAME = "iOS极速签发助手"
VERSION = "v1.0.0"
ZIP_NAME = f"iOS-QuickSigner-{VERSION}-Windows-x64.zip"

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"
RELEASE_DIR = DIST_DIR / APP_NAME
ZIP_PATH = DIST_DIR / ZIP_NAME


def clean_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def build_exe() -> None:
    clean_dir(BUILD_DIR)
    clean_dir(RELEASE_DIR)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()

    icon_path = ROOT / "ui" / "assets" / "app.ico"
    ca_path = ROOT / "core" / "apple_gsa_ca.pem"
    assets_dir = ROOT / "ui" / "assets"
    plumesign_exe = ROOT / "bin" / "plumesign.exe"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BUILD_DIR),
        "--add-data",
        f"{ca_path};core",
        "--add-data",
        f"{assets_dir};ui/assets",
        "--collect-data",
        "certifi",
    ]

    if icon_path.is_file():
        cmd.extend(["--icon", str(icon_path)])

    if plumesign_exe.is_file() and plumesign_exe.stat().st_size > 100_000:
        cmd.extend(["--add-binary", f"{plumesign_exe};bin"])
        print(f"[build] Bundling local signing kernel: {plumesign_exe}")
    else:
        print("[build] Note: bin/plumesign.exe not found locally; packaged app will auto-download it on first run.")

    # 注意：保留 PySide6.QtSvg 以便 SVG 图标与勾选框正常渲染
    for excluded in (
        "tkinter",
        "matplotlib",
        "numpy",
        "scipy",
        "pandas",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtNetwork",
        "PySide6.QtPdf",
        "PySide6.QtOpenGL",
        "PySide6.QtTest",
    ):
        cmd.extend(["--exclude-module", excluded])

    cmd.append(str(ROOT / "app.py"))
    print("[build] Running:", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=str(ROOT))


def create_zip() -> None:
    if not RELEASE_DIR.is_dir():
        raise FileNotFoundError(f"Release directory not found: {RELEASE_DIR}")

    # 确保压缩包内不含任何运行态 data/ 或 *.ipa 文件
    runtime_data = RELEASE_DIR / "data"
    if runtime_data.exists():
        shutil.rmtree(runtime_data, ignore_errors=True)

    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(RELEASE_DIR.rglob("*")):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() in (".ipa", ".tipa"):
                continue
            rel = file_path.relative_to(DIST_DIR).as_posix()
            zf.write(file_path, rel)

    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"[build] Created archive: {ZIP_PATH} ({size_mb:.1f} MB)")


def main() -> int:
    build_exe()
    create_zip()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
