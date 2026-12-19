"""Windows 10/11 原生半透明毛玻璃（DWM Acrylic / BlurBehind）窗口效果辅助模块。"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtWidgets import QWidget

# DWM 属性常量
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_SYSTEMBACKDROP_TYPE = 38

# 圆角与边框偏好
DWMWCP_ROUND = 2
DWMWA_COLOR_NONE = 0xFFFFFFFE

# 系统背景材质
DWMSBT_AUTO = 0
DWMSBT_NONE = 1
DWMSBT_MAINWINDOW = 2       # Mica
DWMSBT_TRANSIENTWINDOW = 3  # Acrylic 毛玻璃
DWMSBT_TABBEDWINDOW = 4     # Tabbed Mica

# SetWindowCompositionAttribute 常量（兼容回退方案）
WCA_ACCENT_POLICY = 19
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


def _set_dwm_attr(dwmapi, hwnd: int, attr: int, value: int) -> bool:
    c_val = ctypes.c_int(value)
    hr = dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(hwnd),
        ctypes.c_uint(attr),
        ctypes.byref(c_val),
        ctypes.sizeof(c_val),
    )
    return hr == 0


def _disable_dwm_border(dwmapi, hwnd: int) -> bool:
    c_val = ctypes.c_uint32(DWMWA_COLOR_NONE)
    hr = dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(hwnd),
        ctypes.c_uint(DWMWA_BORDER_COLOR),
        ctypes.byref(c_val),
        ctypes.sizeof(c_val),
    )
    return hr == 0


# Win32 SetWindowPos / DeferWindowPos 常量
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200
SWP_SHOWWINDOW = 0x0040

_USER32_SIGS_READY = False


def _init_user32_signatures() -> None:
    global _USER32_SIGS_READY
    if _USER32_SIGS_READY or sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    user32.BeginDeferWindowPos.argtypes = [ctypes.c_int]
    user32.BeginDeferWindowPos.restype = wintypes.HANDLE
    user32.DeferWindowPos.argtypes = [
        wintypes.HANDLE,
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.DeferWindowPos.restype = wintypes.HANDLE
    user32.EndDeferWindowPos.argtypes = [wintypes.HANDLE]
    user32.EndDeferWindowPos.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    _USER32_SIGS_READY = True


def _apply_composition_accent(
    hwnd: int,
    accent_state: int = ACCENT_ENABLE_ACRYLICBLURBEHIND,
    gradient_color: int = 0x0198A2B0,  # AABBGGRR 平衡中性微染，让羽化边缘自然融入背景
) -> bool:
    try:
        user32 = ctypes.windll.user32
        accent = _ACCENT_POLICY()
        accent.AccentState = accent_state
        # 关键：Windows 11 26H2 下 AccentFlags=2 会启用高不透明 Luminosity 白膜；设为 0 才是真实半透明毛玻璃
        accent.AccentFlags = 0
        accent.GradientColor = gradient_color
        accent.AnimationId = 0

        data = _WINDOWCOMPOSITIONATTRIBDATA()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.addressof(accent)
        data.SizeOfData = ctypes.sizeof(accent)

        user32.SetWindowCompositionAttribute.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(_WINDOWCOMPOSITIONATTRIBDATA),
        ]
        user32.SetWindowCompositionAttribute.restype = wintypes.BOOL
        return bool(user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(data)))
    except Exception:
        return False


def enable_window_acrylic(
    widget: QWidget,
    prefer_composition: bool = True,
    gradient_color: int = 0x0198A2B0,
) -> bool:
    """为顶层 Qt 窗口开启 Windows 原生无边框 Acrylic 毛玻璃背景与圆角。"""
    if sys.platform != "win32":
        return False

    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
    except Exception:
        return False

    dwmapi = ctypes.windll.dwmapi
    dwmapi.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
    dwmapi.DwmExtendFrameIntoClientArea.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(_MARGINS),
    ]
    dwmapi.DwmExtendFrameIntoClientArea.restype = ctypes.c_long

    # 亮色浅白主题毛玻璃 + 原生 8px 圆角裁切 + 移除 1px 硬边框便于边缘羽化
    _set_dwm_attr(dwmapi, hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 0)
    _set_dwm_attr(dwmapi, hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
    _disable_dwm_border(dwmapi, hwnd)

    if prefer_composition:
        # 优先使用 AccentFlags=0 的原生 Acrylic，避免 Windows 11 白膜遮蔽背景
        if _apply_composition_accent(hwnd, ACCENT_ENABLE_ACRYLICBLURBEHIND, gradient_color):
            return True
        if _apply_composition_accent(hwnd, ACCENT_ENABLE_BLURBEHIND, 0):
            return True

    margins = _MARGINS(-1, -1, -1, -1)
    dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))

    ok_backdrop = _set_dwm_attr(dwmapi, hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW)
    if ok_backdrop:
        return True

    # 最终回退
    if _apply_composition_accent(hwnd, ACCENT_ENABLE_ACRYLICBLURBEHIND, gradient_color):
        return True
    return _apply_composition_accent(hwnd, ACCENT_ENABLE_BLURBEHIND, 0)


class _CardAcrylicUnderlay(QWidget):
    """仅垫在每张毛玻璃卡片下方的轻量级无焦点 Acrylic 模糊垫层（避免外窗矩形边界）。"""

    def __init__(self, stays_on_top: bool = False):
        super().__init__(None)
        self.stays_on_top = stays_on_top
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if stays_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self._applied = False

    def ensure_acrylic(self) -> None:
        if not self._applied:
            self._applied = True
            enable_window_acrylic(self, gradient_color=0x04F0F6FF)


class GlassUnderlayManager(QObject):
    """同步管理宿主页内每张顶层 GlassCard 下方的 DWM Acrylic 模糊垫层。"""

    def __init__(self, host: QWidget, root_panel: QWidget, card_cls: type, inset_px: int = 2):
        super().__init__(host)
        self.host = host
        self.root_panel = root_panel
        self.card_cls = card_cls
        self.inset_px = inset_px
        self._pool: list[_CardAcrylicUnderlay] = []
        self._sync_queued = False
        _init_user32_signatures()
        host.installEventFilter(self)
        root_panel.installEventFilter(self)

    def schedule_sync(self) -> None:
        if not self._sync_queued:
            self._sync_queued = True
            QTimer.singleShot(0, self._run_queued_sync)

    def _run_queued_sync(self) -> None:
        self._sync_queued = False
        self.sync()

    def hide_all(self) -> None:
        for u in self._pool:
            if u.isVisible():
                u.hide()

    def destroy_all(self) -> None:
        for u in self._pool:
            u.close()
            u.deleteLater()
        self._pool.clear()

    def eventFilter(self, obj, event) -> bool:
        t = event.type()
        if obj is self.host:
            if t in (QEvent.Type.Move, QEvent.Type.Resize):
                self.sync()
                self.schedule_sync()
            elif t in (QEvent.Type.Show, QEvent.Type.WindowActivate, QEvent.Type.LayoutRequest):
                self.schedule_sync()
            elif t == QEvent.Type.ActivationChange:
                if self.host.isActiveWindow():
                    self.sync()
            elif t in (QEvent.Type.Hide, QEvent.Type.WindowStateChange):
                if not self.host.isVisible() or self.host.isMinimized():
                    self.hide_all()
                else:
                    self.schedule_sync()
            elif t == QEvent.Type.Close:
                self.destroy_all()
        elif obj is self.root_panel:
            if t in (QEvent.Type.LayoutRequest, QEvent.Type.Resize, QEvent.Type.Show):
                self.schedule_sync()
        return False

    def sync(self) -> None:
        if sys.platform != "win32" or not self.host.isVisible() or self.host.isMinimized():
            self.hide_all()
            return

        _init_user32_signatures()
        cards = [
            c
            for c in self.root_panel.findChildren(
                self.card_cls, options=Qt.FindChildOption.FindDirectChildrenOnly
            )
            if c.isVisible() and c.width() > 10 and c.height() > 10
        ]

        on_top = bool(self.host.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        if self._pool and self._pool[0].stays_on_top != on_top:
            self.destroy_all()

        while len(self._pool) < len(cards):
            self._pool.append(_CardAcrylicUnderlay(stays_on_top=on_top))
        for u in self._pool[len(cards):]:
            if u.isVisible():
                u.hide()

        if not cards:
            return

        try:
            host_hwnd = int(self.host.winId())
        except Exception:
            return
        if not host_hwnd:
            return

        user32 = ctypes.windll.user32
        hrc = wintypes.RECT()
        if not user32.GetWindowRect(wintypes.HWND(host_hwnd), ctypes.byref(hrc)):
            return

        dpr = max(1.0, self.host.devicePixelRatioF())
        ins = self.inset_px

        for u in self._pool[: len(cards)]:
            if not u.isVisible():
                u.show()
            u.ensure_acrylic()

        hdwp = user32.BeginDeferWindowPos(len(cards))
        prev_hwnd = host_hwnd
        for card, u in zip(cards, self._pool):
            tl = card.mapTo(self.host, QPoint(ins, ins))
            br = card.mapTo(self.host, QPoint(card.width() - ins, card.height() - ins))
            x = hrc.left + int(round(tl.x() * dpr))
            y = hrc.top + int(round(tl.y() * dpr))
            w = max(4, int(round((br.x() - tl.x()) * dpr)))
            h = max(4, int(round((br.y() - tl.y()) * dpr)))
            uh = int(u.winId())
            if hdwp:
                hdwp = user32.DeferWindowPos(
                    hdwp,
                    wintypes.HWND(uh),
                    wintypes.HWND(prev_hwnd),
                    x,
                    y,
                    w,
                    h,
                    SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_SHOWWINDOW,
                )
            prev_hwnd = uh
        if hdwp:
            user32.EndDeferWindowPos(hdwp)
