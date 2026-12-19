"""官方 Apple 独立 USB 驱动（AppleMobileDeviceSupport64.msi）自动下载、提取与静默安装模块。

工作原理：
1. 请求 Apple 官方常青桌面版 64 位安装器地址，解析 PE `.rsrc` 中的 `CABINET` 资源偏移。
2. 利用 HTTP Range 并发分段下载该 CAB 资源（不支持 Range 时自动回退为单流下载并本地定位 MSCF）。
3. 使用 Windows 内置 `expand.exe` 提取独立的 `AppleMobileDeviceSupport64.msi`（不安装 iTunes 主程序）。
4. 通过单次 UAC 提权（64 位安全 `ShellExecuteExW`）静默安装 MSI，并将 `Apple Mobile Device Service` 设为自动启动并拉起。
"""

from __future__ import annotations

import concurrent.futures
import ctypes
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Optional

import certifi
import requests
from PySide6.QtCore import QThread, Signal

from core.usbmux import CREATE_NO_WINDOW, check_amds_service, start_amds_service_elevated

APPLE_WIN64_INSTALLER_URL = "https://www.apple.com/itunes/download/win64"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) iOS-QuickSigner/1.0"
MSI_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
CAB_MAGIC = b"MSCF"

SEE_MASK_NOCLOSEPROCESS = 0x00000040
SW_HIDE = 0
ERROR_CANCELLED = 1223
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
INFINITE = 0xFFFFFFFF

_PARALLEL_WORKERS = 4
_CHUNK_SIZE = 256 * 1024
_MIN_RANGE_LENGTH = 8 * 1024 * 1024
_MIN_MSI_BYTES = 5_000_000


class DriverInstallCancelled(Exception):
    """用户取消了驱动安装任务。"""


class DriverInstallError(Exception):
    """驱动下载、提取或安装过程中的可展示错误。"""


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def _setup_win32_apis():
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL

    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD

    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return shell32, kernel32


def _check_cancel(cancel_check: Optional[Callable[[], bool]]) -> None:
    if cancel_check and cancel_check():
        raise DriverInstallCancelled("已取消驱动安装")


def _parse_content_range_total(header_val: Optional[str]) -> Optional[int]:
    if not header_val:
        return None
    m = re.search(r"/(\d+)\s*$", header_val)
    return int(m.group(1)) if m else None


def _find_rsrc_section(pe_header: bytes) -> Optional[tuple[int, int, int]]:
    if len(pe_header) < 0x40 or pe_header[:2] != b"MZ":
        return None
    e_lfanew = struct.unpack_from("<I", pe_header, 0x3C)[0]
    if e_lfanew + 24 > len(pe_header) or pe_header[e_lfanew : e_lfanew + 4] != b"PE\x00\x00":
        return None
    num_sections = struct.unpack_from("<H", pe_header, e_lfanew + 6)[0]
    opt_size = struct.unpack_from("<H", pe_header, e_lfanew + 20)[0]
    sec_off = e_lfanew + 24 + opt_size
    for i in range(num_sections):
        pos = sec_off + i * 40
        if pos + 40 > len(pe_header):
            break
        raw_name = pe_header[pos : pos + 8].rstrip(b"\x00")
        if raw_name == b".rsrc":
            _vsize, rva, raw_size, raw_ptr = struct.unpack_from("<IIII", pe_header, pos + 8)
            return rva, raw_ptr, raw_size
    return None


def _find_cabinet_resource_entry(
    rsrc_buf: bytes, rsrc_rva: int, rsrc_raw: int
) -> Optional[tuple[int, int]]:
    """在 PE 资源目录树中查找 /10/CABINET/* (RT_RCDATA -> CABINET)。"""

    def read_name(name_id: int) -> str:
        if not (name_id & 0x80000000):
            return str(name_id)
        off = name_id & 0x7FFFFFFF
        if off + 2 > len(rsrc_buf):
            return ""
        ln = struct.unpack_from("<H", rsrc_buf, off)[0]
        end = off + 2 + ln * 2
        if end > len(rsrc_buf):
            return ""
        return rsrc_buf[off + 2 : end].decode("utf-16le", errors="replace")

    def list_entries(dir_off: int) -> list[tuple[str, bool, int]]:
        if dir_off + 16 > len(rsrc_buf):
            return []
        named_n, id_n = struct.unpack_from("<HH", rsrc_buf, dir_off + 12)
        entries: list[tuple[str, bool, int]] = []
        for i in range(named_n + id_n):
            pos = dir_off + 16 + i * 8
            if pos + 8 > len(rsrc_buf):
                break
            name_id, sub_off = struct.unpack_from("<II", rsrc_buf, pos)
            is_dir = bool(sub_off & 0x80000000)
            entries.append((read_name(name_id), is_dir, sub_off & 0x7FFFFFFF))
        return entries

    for type_name, is_dir, type_off in list_entries(0):
        if type_name != "10" or not is_dir:
            continue
        for res_name, res_is_dir, res_off in list_entries(type_off):
            if res_name.upper() != "CABINET" or not res_is_dir:
                continue
            for _lang, lang_is_dir, data_entry_off in list_entries(res_off):
                if lang_is_dir or data_entry_off + 16 > len(rsrc_buf):
                    continue
                data_rva, size, _cp, _reserved = struct.unpack_from("<IIII", rsrc_buf, data_entry_off)
                if size > 0 and data_rva >= rsrc_rva:
                    file_off = rsrc_raw + (data_rva - rsrc_rva)
                    return file_off, size
    return None


def _verify_cab_header(cab_hdr: bytes, expected_size: Optional[int] = None) -> bool:
    if len(cab_hdr) < 36 or cab_hdr[:4] != CAB_MAGIC:
        return False
    _sig, _r1, cb_cab, _r2, coff_files, _r3, _vmin, _vmaj, c_folders, c_files, _flags, _sid, _icab = (
        struct.unpack_from("<IIIIIIBBHHHHH", cab_hdr, 0)
    )
    if c_folders < 1 or c_files < 1 or coff_files >= cb_cab:
        return False
    if expected_size is not None and cb_cab != expected_size:
        return False
    return True


def locate_remote_apple_cab(
    url: str = APPLE_WIN64_INSTALLER_URL,
    timeout: float = 20.0,
) -> tuple[str, int, int, bool]:
    """定位官方 iTunes64Setup.exe 内嵌的 CABINET 资源偏移与大小。

    返回: `(final_url, cab_offset, cab_size, supports_range)`。
    若未来安装器布局变化导致无法从 `.rsrc` 定位，则回退为整包信息 `(final_url, 0, total_size, supports_range)`。
    """
    verify = certifi.where()
    headers = {"User-Agent": USER_AGENT, "Range": "bytes=0-4095"}

    with requests.Session() as sess:
        resp = sess.get(url, headers=headers, timeout=timeout, allow_redirects=True, verify=verify)
        if resp.status_code not in (200, 206):
            raise DriverInstallError(f"连接 Apple 官方服务器失败（HTTP {resp.status_code}）。")

        final_url = resp.url
        supports_range = resp.status_code == 206 or "bytes" in (
            resp.headers.get("Accept-Ranges", "").lower()
        )
        total_size = _parse_content_range_total(resp.headers.get("Content-Range"))
        if total_size is None:
            cl = resp.headers.get("Content-Length")
            total_size = int(cl) if cl and cl.isdigit() else 0

        if resp.status_code == 200:
            # 服务端忽略了 Range，直接返回整包大小与偏移 0
            return final_url, 0, total_size or len(resp.content), False

        pe_hdr = resp.content
        rsrc = _find_rsrc_section(pe_hdr)
        if not rsrc:
            return final_url, 0, total_size, supports_range

        rsrc_rva, rsrc_raw, rsrc_size = rsrc
        read_len = min(65536, rsrc_size)
        r2 = sess.get(
            final_url,
            headers={"User-Agent": USER_AGENT, "Range": f"bytes={rsrc_raw}-{rsrc_raw + read_len - 1}"},
            timeout=timeout,
            verify=verify,
        )
        if r2.status_code != 206:
            return final_url, 0, total_size, supports_range

        found = _find_cabinet_resource_entry(r2.content, rsrc_rva, rsrc_raw)
        if not found:
            return final_url, 0, total_size, supports_range

        cab_offset, cab_size = found
        r3 = sess.get(
            final_url,
            headers={"User-Agent": USER_AGENT, "Range": f"bytes={cab_offset}-{cab_offset + 63}"},
            timeout=timeout,
            verify=verify,
        )
        if r3.status_code == 206 and _verify_cab_header(r3.content, expected_size=cab_size):
            return final_url, cab_offset, cab_size, True

        return final_url, 0, total_size, supports_range


def _carve_embedded_cab_from_file(src_path: Path, dst_cab_path: Path) -> Path:
    """当回退为整包下载时，在本地 PE `.rsrc` 或文件流中提取合法的 CABINET 片段。"""
    with open(src_path, "rb") as f:
        pe_hdr = f.read(4096)
        if len(pe_hdr) >= 36 and _verify_cab_header(pe_hdr[:64]):
            return src_path

        rsrc = _find_rsrc_section(pe_hdr)
        if rsrc:
            rsrc_rva, rsrc_raw, rsrc_size = rsrc
            f.seek(rsrc_raw)
            rsrc_buf = f.read(min(65536, rsrc_size))
            found = _find_cabinet_resource_entry(rsrc_buf, rsrc_rva, rsrc_raw)
            if found:
                cab_off, cab_size = found
                f.seek(cab_off)
                hdr = f.read(64)
                if _verify_cab_header(hdr, expected_size=cab_size):
                    f.seek(cab_off)
                    with open(dst_cab_path, "wb") as out:
                        remaining = cab_size
                        while remaining > 0:
                            chunk = f.read(min(_CHUNK_SIZE, remaining))
                            if not chunk:
                                break
                            out.write(chunk)
                            remaining -= len(chunk)
                    if remaining == 0:
                        return dst_cab_path

    raise DriverInstallError("未能从 Apple 官方安装器中定位独立驱动 CAB 资源。")


def _download_single_stream(
    url: str,
    start_offset: int,
    length: int,
    dest_path: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
    progress_cb: Optional[Callable[[int], None]] = None,
    timeout: float = 30.0,
) -> Path:
    """单流回退下载：若服务器忽略 Range，则在下载完成后本地剥离 CAB。"""
    verify = certifi.where()
    headers = {"User-Agent": USER_AGENT}
    use_range = start_offset > 0 and length > 0
    if use_range:
        headers["Range"] = f"bytes={start_offset}-{start_offset + length - 1}"

    tmp_path = dest_path.with_suffix(".download")
    downloaded = 0
    last_pct = -1
    expected = length if use_range else 0

    with requests.get(
        url, headers=headers, stream=True, timeout=timeout, allow_redirects=True, verify=verify
    ) as resp:
        if resp.status_code not in (200, 206):
            raise DriverInstallError(f"下载 Apple 官方驱动失败（HTTP {resp.status_code}）。")
        got_full_file = resp.status_code == 200
        if got_full_file:
            cl = resp.headers.get("Content-Length")
            expected = int(cl) if cl and cl.isdigit() else length

        with open(tmp_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=_CHUNK_SIZE):
                _check_cancel(cancel_check)
                if not chunk:
                    continue
                f.write(chunk)
                downloaded += len(chunk)
                if expected > 0 and progress_cb:
                    pct = min(99, int(downloaded * 100 / expected))
                    if pct != last_pct:
                        last_pct = pct
                        progress_cb(pct)

    try:
        if got_full_file or start_offset == 0:
            carved = _carve_embedded_cab_from_file(tmp_path, dest_path)
            if carved == tmp_path:
                tmp_path.replace(dest_path)
            else:
                tmp_path.unlink(missing_ok=True)
        else:
            if length > 0 and downloaded != length:
                raise DriverInstallError(f"驱动包下载不完整（{downloaded}/{length} 字节）。")
            tmp_path.replace(dest_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    if progress_cb:
        progress_cb(100)
    return dest_path


def download_apple_cab(
    url: str,
    start_offset: int,
    length: int,
    dest_cab_path: Path,
    supports_range: bool,
    cancel_check: Optional[Callable[[], bool]] = None,
    progress_cb: Optional[Callable[[int], None]] = None,
    timeout: float = 30.0,
) -> Path:
    """并发 HTTP Range 下载 CABINET；任一分片异常时自动回退至单流下载。"""
    dest_cab_path.parent.mkdir(parents=True, exist_ok=True)

    if not supports_range or length < _MIN_RANGE_LENGTH:
        return _download_single_stream(
            url, start_offset, length, dest_cab_path, cancel_check, progress_cb, timeout
        )

    # 预分配目标文件大小，供多个线程按各自偏移独立写入
    with open(dest_cab_path, "wb") as f:
        f.truncate(length)

    seg_size = (length + _PARALLEL_WORKERS - 1) // _PARALLEL_WORKERS
    segments: list[tuple[int, int]] = []
    for i in range(_PARALLEL_WORKERS):
        rel_start = i * seg_size
        if rel_start >= length:
            break
        rel_end = min(length - 1, rel_start + seg_size - 1)
        segments.append((rel_start, rel_end))

    lock = threading.Lock()
    downloaded_total = 0
    last_pct = -1
    verify = certifi.where()

    def fetch_segment(rel_start: int, rel_end: int) -> None:
        nonlocal downloaded_total, last_pct
        abs_start = start_offset + rel_start
        abs_end = start_offset + rel_end
        expected_seg = rel_end - rel_start + 1
        written = 0
        headers = {
            "User-Agent": USER_AGENT,
            "Range": f"bytes={abs_start}-{abs_end}",
        }
        with requests.get(
            url, headers=headers, stream=True, timeout=timeout, allow_redirects=True, verify=verify
        ) as resp:
            if resp.status_code != 206:
                raise RuntimeError(f"Expected HTTP 206, got {resp.status_code}")
            with open(dest_cab_path, "r+b") as fh:
                fh.seek(rel_start)
                for chunk in resp.iter_content(chunk_size=_CHUNK_SIZE):
                    _check_cancel(cancel_check)
                    if not chunk:
                        continue
                    fh.write(chunk)
                    written += len(chunk)
                    with lock:
                        downloaded_total += len(chunk)
                        if progress_cb:
                            pct = min(99, int(downloaded_total * 100 / length))
                            if pct != last_pct:
                                last_pct = pct
                                progress_cb(pct)
        if written != expected_seg:
            raise RuntimeError(f"Segment incomplete: {written}/{expected_seg}")

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(segments)) as pool:
            futs = [pool.submit(fetch_segment, s, e) for s, e in segments]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()
    except DriverInstallCancelled:
        dest_cab_path.unlink(missing_ok=True)
        raise
    except Exception:
        dest_cab_path.unlink(missing_ok=True)
        return _download_single_stream(
            url, start_offset, length, dest_cab_path, cancel_check, progress_cb, timeout
        )

    # 若服务端最初未能精确给出 CAB 偏移（start_offset == 0），本地再剥离出 CAB
    if start_offset == 0:
        with open(dest_cab_path, "rb") as f:
            head = f.read(64)
        if not _verify_cab_header(head):
            raw_exe = dest_cab_path.with_suffix(".exe")
            dest_cab_path.replace(raw_exe)
            try:
                _carve_embedded_cab_from_file(raw_exe, dest_cab_path)
            finally:
                raw_exe.unlink(missing_ok=True)

    with open(dest_cab_path, "rb") as f:
        if not _verify_cab_header(f.read(64)):
            dest_cab_path.unlink(missing_ok=True)
            raise DriverInstallError("下载的官方驱动 CAB 校验失败，请重试。")

    if progress_cb:
        progress_cb(100)
    return dest_cab_path


def extract_amds_msi(cab_path: Path, work_dir: Path) -> Path:
    """调用 Windows 内置 expand.exe 提取 AppleMobileDeviceSupport64.msi 并清理 CAB。"""
    sys_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    expand_exe = sys_root / "System32" / "expand.exe"
    expand_cmd = str(expand_exe) if expand_exe.is_file() else "expand.exe"

    work_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [expand_cmd, str(cab_path), "-F:AppleMobileDeviceSupport*.msi", str(work_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
        timeout=180,
    )

    candidates = sorted(work_dir.glob("AppleMobileDeviceSupport*.msi"))
    if not candidates:
        # 兼容部分旧版本 CAB 文件名大小写或 expand 输出差异
        detail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        raise DriverInstallError(f"提取独立驱动 MSI 失败：{detail[:240] or f'退出码 {proc.returncode}'}")

    msi_path = candidates[0]
    if msi_path.stat().st_size < _MIN_MSI_BYTES:
        raise DriverInstallError("提取到的驱动安装包大小异常，请重试。")

    with open(msi_path, "rb") as f:
        magic = f.read(8)
    if magic != MSI_OLE_MAGIC:
        raise DriverInstallError("提取到的驱动安装包格式无效（非标准 MSI）。")

    # 立即删除 ~193 MB CAB 文件以释放临时空间
    cab_path.unlink(missing_ok=True)
    return msi_path


def run_elevated_cmd_script(
    script_path: Path,
    args: list[str],
    work_dir: Path,
    verb: Optional[str] = "runas",
    cancel_check: Optional[Callable[[], bool]] = None,
    timeout_sec: float = 300.0,
) -> int:
    """使用 64 位安全的 ShellExecuteExW 运行批处理脚本并返回退出码。"""
    shell32, kernel32 = _setup_win32_apis()
    cmd_exe = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")

    quoted_parts = [f'"{script_path}"'] + [f'"{a}"' for a in args]
    params = f'/c "{" ".join(quoted_parts)}"'

    sei = _SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.hwnd = None
    sei.lpVerb = verb
    sei.lpFile = cmd_exe
    sei.lpParameters = params
    sei.lpDirectory = str(work_dir)
    sei.nShow = SW_HIDE

    ok = shell32.ShellExecuteExW(ctypes.byref(sei))
    if not ok:
        err = ctypes.get_last_error()
        if err == ERROR_CANCELLED:
            raise DriverInstallError("已取消管理员权限授权，驱动未安装。")
        raise DriverInstallError(f"无法启动提权安装程序（错误码 {err}）。")

    h_proc = sei.hProcess
    if not h_proc:
        return 0

    try:
        deadline = time.monotonic() + timeout_sec
        while True:
            rc = kernel32.WaitForSingleObject(h_proc, 250)
            if rc == WAIT_OBJECT_0:
                break
            if rc != WAIT_TIMEOUT:
                raise DriverInstallError(f"等待安装进程失败（状态码 {rc}）。")
            if cancel_check and cancel_check():
                # 不强杀 msiexec 以防损坏 Windows Installer 状态，仅停止前台等待提示
                raise DriverInstallCancelled("已中止等待驱动安装（后台安装可能仍在收尾）。")
            if time.monotonic() > deadline:
                raise DriverInstallError("等待驱动安装超时，请稍后点击“刷新”检查状态。")

        exit_code = wintypes.DWORD(0)
        if not kernel32.GetExitCodeProcess(h_proc, ctypes.byref(exit_code)):
            return -1
        return int(exit_code.value)
    finally:
        kernel32.CloseHandle(h_proc)


def install_amds_msi_elevated(
    msi_path: Path,
    work_dir: Path,
    cancel_check: Optional[Callable[[], bool]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> None:
    """单次 UAC 提权静默安装 AppleMobileDeviceSupport64.msi 并启动服务。"""
    script_path = work_dir / "install_amds.cmd"
    script_content = (
        "@echo off\r\n"
        '"%SystemRoot%\\System32\\msiexec.exe" /i "%~1" /qn /norestart REBOOT=ReallySuppress\r\n'
        'set "MSI_ERR=%ERRORLEVEL%"\r\n'
        '"%SystemRoot%\\System32\\sc.exe" config "Apple Mobile Device Service" start= auto >nul 2>&1\r\n'
        '"%SystemRoot%\\System32\\net.exe" start "Apple Mobile Device Service" >nul 2>&1\r\n'
        "exit /b %MSI_ERR%\r\n"
    )
    script_path.write_text(script_content, encoding="utf-8")

    if progress_cb:
        progress_cb("请在权限弹窗点“是”完成安装...")

    exit_code = run_elevated_cmd_script(
        script_path=script_path,
        args=[str(msi_path)],
        work_dir=work_dir,
        verb="runas",
        cancel_check=cancel_check,
        timeout_sec=300.0,
    )

    if exit_code not in (0, 3010):
        raise DriverInstallError(f"官方驱动安装程序返回错误码 {exit_code}。")

    if progress_cb:
        progress_cb("正在启动 Apple 驱动服务...")

    for _ in range(20):
        status = check_amds_service().get("status")
        if status == "RUNNING":
            return
        time.sleep(0.5)

    # 若 MSI 安装成功但服务未及时拉起，尝试单独启动一次
    final_status = check_amds_service().get("status")
    if final_status == "STOPPED":
        if start_amds_service_elevated():
            return
        raise DriverInstallError("驱动已安装，但服务尚未启动，请点击“启动驱动”重试。")

    if final_status != "RUNNING":
        raise DriverInstallError("安装已完成，但未检测到服务运行，请重启电脑或点击“刷新”重试。")


class DriverInstallWorker(QThread):
    """后台线程：自动下载、提取并静默安装 Apple 官方独立 USB 驱动。"""

    progress_signal = Signal(str)
    finished_signal = Signal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def _is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        work_dir = Path(tempfile.mkdtemp(prefix="ios_quicksigner_driver_"))
        cab_path = work_dir / "apple_driver.cab"
        try:
            self.progress_signal.emit("正在连接 Apple 官方服务器...")
            final_url, cab_offset, cab_size, supports_range = locate_remote_apple_cab()
            _check_cancel(self._is_cancelled)

            download_apple_cab(
                url=final_url,
                start_offset=cab_offset,
                length=cab_size,
                dest_cab_path=cab_path,
                supports_range=supports_range,
                cancel_check=self._is_cancelled,
                progress_cb=lambda pct: self.progress_signal.emit(f"正在下载官方驱动 {pct}%..."),
            )
            _check_cancel(self._is_cancelled)

            self.progress_signal.emit("正在提取官方独立驱动包...")
            msi_path = extract_amds_msi(cab_path, work_dir)
            _check_cancel(self._is_cancelled)

            install_amds_msi_elevated(
                msi_path=msi_path,
                work_dir=work_dir,
                cancel_check=self._is_cancelled,
                progress_cb=lambda msg: self.progress_signal.emit(msg),
            )
            self.finished_signal.emit(True, "Apple 官方独立驱动已安装并启动。")
        except DriverInstallCancelled as exc:
            self.finished_signal.emit(False, str(exc))
        except DriverInstallError as exc:
            self.finished_signal.emit(False, str(exc))
        except Exception as exc:
            self.finished_signal.emit(False, f"自动部署驱动失败：{exc}")
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
