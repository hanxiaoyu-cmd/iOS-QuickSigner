"""高颜值自定义矢量控件：品牌 Logo、状态徽标、分段选择器、连线四步进度条、IPA 卡片与 7 天历史行。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.account_store import RenewRecord
from core.ipa_parser import IpaInfo


def apply_card_shadow(
    widget: QWidget, blur: int = 22, y_offset: int = 4, alpha: int = 16
) -> None:
    """保留向后兼容签名；毛玻璃模式下由 GlassCard 自绘边缘高光，避免 Qt 阴影脏底。"""
    return


def make_action_icon(kind: str, color: str = "#FFFFFF", size: int = 20) -> QIcon:
    """绘制 2x HiDPI 矢量操作图标：first_sign（下签）、renew（续签）、select_ipa（选择安装包）。"""

    def _render(col: QColor) -> QPixmap:
        px = max(16, int(size * 2))
        canvas = QPixmap(px, px)
        canvas.fill(Qt.GlobalColor.transparent)
        canvas.setDevicePixelRatio(2.0)

        s = float(size)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if kind == "first_sign":
            lw = max(1.6, s * 0.095)
            pen = QPen(col, lw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)

            # 底部圆角落签托盘
            tray = QPainterPath()
            tray.moveTo(s * 0.18, s * 0.56)
            tray.lineTo(s * 0.18, s * 0.72)
            tray.quadTo(s * 0.18, s * 0.82, s * 0.28, s * 0.82)
            tray.lineTo(s * 0.72, s * 0.82)
            tray.quadTo(s * 0.82, s * 0.82, s * 0.82, s * 0.72)
            tray.lineTo(s * 0.82, s * 0.56)
            p.drawPath(tray)

            # 中心向下落签箭头
            p.drawLine(QPointF(s * 0.48, s * 0.16), QPointF(s * 0.48, s * 0.63))
            arrow = QPainterPath()
            arrow.moveTo(s * 0.32, s * 0.48)
            arrow.lineTo(s * 0.48, s * 0.64)
            arrow.lineTo(s * 0.64, s * 0.48)
            p.drawPath(arrow)

            # 右上角四角签发星芒 ✦
            cx, cy = s * 0.78, s * 0.23
            r_out, r_in = s * 0.14, s * 0.042
            star = QPainterPath()
            star.moveTo(cx, cy - r_out)
            star.quadTo(cx + r_in * 0.45, cy - r_in * 0.45, cx + r_out, cy)
            star.quadTo(cx + r_in * 0.45, cy + r_in * 0.45, cx, cy + r_out)
            star.quadTo(cx - r_in * 0.45, cy + r_in * 0.45, cx - r_out, cy)
            star.quadTo(cx - r_in * 0.45, cy - r_in * 0.45, cx, cy - r_out)
            star.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPath(star)

        elif kind == "renew":
            lw = max(1.5, s * 0.092)
            pen = QPen(col, lw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)

            arc_rect = QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72)
            p.drawArc(arc_rect, 30 * 16, 135 * 16)
            p.drawArc(arc_rect, 210 * 16, 135 * 16)

            # 上圆弧右端箭头 (~30°)
            top_tip = QPointF(s * 0.81, s * 0.32)
            p.drawLine(top_tip, QPointF(s * 0.69, s * 0.32))
            p.drawLine(top_tip, QPointF(s * 0.81, s * 0.19))

            # 下圆弧左端箭头 (~210°)
            bot_tip = QPointF(s * 0.19, s * 0.68)
            p.drawLine(bot_tip, QPointF(s * 0.31, s * 0.68))
            p.drawLine(bot_tip, QPointF(s * 0.19, s * 0.81))

            # 中心核验对勾
            chk = QPainterPath()
            chk.moveTo(s * 0.37, s * 0.51)
            chk.lineTo(s * 0.46, s * 0.60)
            chk.lineTo(s * 0.64, s * 0.41)
            p.drawPath(chk)

        elif kind == "lock":
            lw = max(1.3, s * 0.10)
            pen = QPen(col, lw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(s * 0.21, s * 0.45, s * 0.58, s * 0.41), s * 0.11, s * 0.11)
            p.drawArc(QRectF(s * 0.31, s * 0.16, s * 0.38, s * 0.42), 0, 180 * 16)
            p.drawLine(QPointF(s * 0.31, s * 0.37), QPointF(s * 0.31, s * 0.45))
            p.drawLine(QPointF(s * 0.69, s * 0.37), QPointF(s * 0.69, s * 0.45))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(s * 0.50, s * 0.65), s * 0.065, s * 0.065)

        else:
            # select_ipa：圆角安装包框 + 中心导入加号
            lw = max(1.5, s * 0.09)
            pen = QPen(col, lw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), s * 0.18, s * 0.18)
            p.drawLine(QPointF(s * 0.50, s * 0.35), QPointF(s * 0.50, s * 0.65))
            p.drawLine(QPointF(s * 0.35, s * 0.50), QPointF(s * 0.65, s * 0.50))

        p.end()
        return canvas

    icon = QIcon()
    icon.addPixmap(_render(QColor(color)), QIcon.Mode.Normal)
    icon.addPixmap(_render(QColor(255, 255, 255, 175)), QIcon.Mode.Disabled)
    return icon


def make_vector_icon_label(
    kind: str, color: str, size: int = 13, parent: Optional[QWidget] = None
) -> QLabel:
    """生成用于内联文字左侧的 2x HiDPI 透明矢量小图标 QLabel。"""
    lbl = QLabel(parent)
    lbl.setFixedSize(size, size)
    lbl.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    lbl.setPixmap(make_action_icon(kind, color, size).pixmap(QSize(size, size)))
    return lbl


class RootGlassPanel(QWidget):
    """顶层零边界五次平滑阶跃（Quintic Smootherstep）羽化冰雾光晕底板。"""

    def __init__(
        self,
        radius: float = 24.0,
        feather: int = 44,
        fill_alpha: int = 96,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._radius = radius
        self._feather = feather
        self._fill_alpha = fill_alpha
        self._cache_key: Optional[tuple] = None
        self._cache_pm: Optional[QPixmap] = None
        self.setObjectName("RootWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def _ensure_feathered_pixmap(self) -> QPixmap:
        dpr = max(1.0, self.devicePixelRatioF())
        w = max(1, self.width())
        h = max(1, self.height())
        key = (w, h, round(dpr, 2), self._radius, self._feather, self._fill_alpha)
        if self._cache_pm is not None and self._cache_key == key:
            return self._cache_pm

        img = QImage(int(round(w * dpr)), int(round(h * dpr)), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.GlobalColor.transparent)

        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 不做硬圆角裁剪，直接填满矩形后交给 2D 五次平滑羽化蒙版雕刻四边与四角
        full_rect = QRectF(0.0, 0.0, float(w), float(h))
        grad = QLinearGradient(0, 0, float(w), float(h))
        grad.setColorAt(0.0, QColor(240, 247, 255, self._fill_alpha))
        grad.setColorAt(0.5, QColor(230, 241, 254, max(20, int(self._fill_alpha * 0.88))))
        grad.setColorAt(1.0, QColor(220, 235, 252, self._fill_alpha))
        p.fillRect(full_rect, grad)

        sheen = QLinearGradient(0, 0, 0, min(140.0, float(h) * 0.24))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 36))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(full_rect, sheen)

        # Perlin 五次 smootherstep: 6u^5 - 15u^4 + 10u^3（一、二阶导数在两端均为 0，零折痕）
        f = min(float(self._feather), float(w) * 0.42, float(h) * 0.42)
        if f > 1.0:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)

            def _apply_quintic_stops(g: QLinearGradient, frac: float) -> None:
                g.setColorAt(0.0, QColor(0, 0, 0, 0))
                g.setColorAt(1.0, QColor(0, 0, 0, 0))
                for u in (0.0, 0.10, 0.20, 0.32, 0.44, 0.56, 0.68, 0.80, 0.90, 1.0):
                    a = int(round(255.0 * (u * u * u * (u * (u * 6.0 - 15.0) + 10.0))))
                    pos = min(0.498, (0.03 + 0.97 * u) * frac)
                    g.setColorAt(pos, QColor(0, 0, 0, a))
                    g.setColorAt(max(0.502, 1.0 - pos), QColor(0, 0, 0, a))

            hg = QLinearGradient(0, 0, float(w), 0)
            _apply_quintic_stops(hg, f / float(w))
            p.fillRect(full_rect, hg)

            vg = QLinearGradient(0, 0, 0, float(h))
            _apply_quintic_stops(vg, f / float(h))
            p.fillRect(full_rect, vg)

        p.end()
        pm = QPixmap.fromImage(img)
        self._cache_key = key
        self._cache_pm = pm
        return pm

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.drawPixmap(0, 0, self._ensure_feathered_pixmap())
        p.end()


class GlassCard(QFrame):
    """Apple iOS 18 Liquid Glass 折射玻璃卡片：外阴影悬浮 + 菲涅尔厚度边 + 方向性高光倒角。"""

    def __init__(
        self,
        radius: float = 18.0,
        alpha_top: int = 112,
        alpha_bottom: int = 78,
        hover_enabled: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._glass_radius = radius
        self._alpha_top = alpha_top
        self._alpha_bottom = alpha_bottom
        self._hover_enabled = hover_enabled
        self._hovered = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFrameShape(QFrame.Shape.NoFrame)

    def enterEvent(self, event) -> None:
        if self._hover_enabled:
            self._hovered = True
            self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_enabled:
            self._hovered = False
            self.update()
        super().leaveEvent(event)

    def _paint_glass_surface(
        self,
        p: QPainter,
        rect: QRectF,
        top_color: QColor,
        bottom_color: QColor,
        border_color: QColor,
        ambient_border: QColor,
        radius: float,
    ) -> None:
        # 预留微距以便绘制 3 层柔和外悬浮阴影，不裁剪不脏底
        r = rect.adjusted(2.2, 1.8, -2.2, -2.6)
        rad = min(radius, r.height() * 0.48, r.width() * 0.48)

        # 1) 3 层外侧悬浮微阴影
        for expand, s_alpha in ((2.2, 9), (1.4, 18), (0.7, 32)):
            sr = r.adjusted(-expand, -expand + 0.6, expand, expand + 1.1)
            sp = QPainterPath()
            sp.addRoundedRect(sr, rad + expand, rad + expand)
            p.setPen(QPen(QColor(8, 15, 30, s_alpha), 1.05))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(sp)

        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)

        # 2) 中部更通透、上下菲涅尔微亮的水晶折射主体
        mid_alpha = max(36, int((top_color.alpha() + bottom_color.alpha()) * 0.41))
        body = QLinearGradient(r.topLeft(), r.bottomRight())
        body.setColorAt(0.00, top_color)
        body.setColorAt(0.38, QColor(246, 251, 255, mid_alpha))
        body.setColorAt(0.70, QColor(240, 248, 255, max(32, int(mid_alpha * 0.94))))
        body.setColorAt(1.00, bottom_color)
        p.fillPath(path, body)

        # 3) 内部表面镜面高光、左上聚光与右下冷青折射回光 + 4 层菲涅尔玻璃厚度边
        p.save()
        p.setClipPath(path)

        sheen_h = min(72.0, r.height() * 0.52)
        sheen = QLinearGradient(r.left(), r.top(), r.left(), r.top() + sheen_h)
        sheen.setColorAt(0.00, QColor(255, 255, 255, 66))
        sheen.setColorAt(0.50, QColor(255, 255, 255, 18))
        sheen.setColorAt(1.00, QColor(255, 255, 255, 0))
        p.fillPath(path, sheen)

        tl_glow = QRadialGradient(
            QPointF(r.left() + r.width() * 0.22, r.top() - r.height() * 0.12),
            max(80.0, r.width() * 0.62),
        )
        tl_glow.setColorAt(0.0, QColor(255, 255, 255, 52))
        tl_glow.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(path, tl_glow)

        br_caustic = QRadialGradient(
            QPointF(r.right() - r.width() * 0.18, r.bottom() + r.height() * 0.15),
            max(70.0, r.width() * 0.50),
        )
        br_caustic.setColorAt(0.0, QColor(186, 230, 253, 40))
        br_caustic.setColorAt(1.0, QColor(186, 230, 253, 0))
        p.fillPath(path, br_caustic)

        for ins, col in (
            (1.3, QColor(255, 255, 255, 76)),
            (2.6, QColor(224, 242, 254, 40)),
            (4.2, QColor(224, 242, 254, 20)),
            (6.0, QColor(255, 255, 255, 10)),
        ):
            ir = r.adjusted(ins, ins, -ins, -ins)
            ip = QPainterPath()
            ip.addRoundedRect(ir, max(2.0, rad - ins), max(2.0, rad - ins))
            p.setPen(QPen(col, 1.35))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(ip)

        p.restore()

        # 4) 135° 方向性菲涅尔双高光玻璃倒角边框
        rim_grad = QLinearGradient(r.topLeft(), r.bottomRight())
        ba = border_color.alpha()
        rim_grad.setColorAt(0.00, QColor(255, 255, 255, min(255, ba + 28)))
        rim_grad.setColorAt(0.24, QColor(235, 246, 255, int(ba * 0.80)))
        rim_grad.setColorAt(0.50, QColor(255, 255, 255, 48))
        rim_grad.setColorAt(0.76, QColor(210, 234, 255, int(ba * 0.54)))
        rim_grad.setColorAt(1.00, QColor(255, 255, 255, int(ba * 0.88)))
        rim_rect = r.adjusted(0.55, 0.55, -0.55, -0.55)
        rim_path = QPainterPath()
        rim_path.addRoundedRect(rim_rect, max(2.0, rad - 0.55), max(2.0, rad - 0.55))
        p.setPen(QPen(rim_grad, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(rim_path)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        boost = 22 if (self._hover_enabled and self._hovered) else 0
        top_c = QColor(255, 255, 255, min(225, self._alpha_top + boost))
        bot_c = QColor(244, 249, 255, min(195, self._alpha_bottom + boost))
        border_c = QColor(255, 255, 255, 238 if self._hovered else 218)
        ambient_c = QColor(59, 130, 246, 65) if (self._hover_enabled and self._hovered) else QColor(15, 23, 42, 30)

        rect = QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        self._paint_glass_surface(p, rect, top_c, bot_c, border_c, ambient_c, self._glass_radius)
        p.end()


class LiquidPrimaryButton(QPushButton):
    """Apple iOS 18 Liquid Glass 蓝宝石液态玻璃主操作胶囊按钮。"""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self._hovered = False
        self.setMinimumHeight(50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(2.5, 2.0, float(self.width()) - 5.0, float(self.height()) - 4.8)
        rad = min(15.0, r.height() * 0.48)
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)

        enabled = self.isEnabled()
        pressed = self.isDown()

        if enabled:
            # 柔和蓝宝石外发光
            glow_a = 58 if self._hovered else 36
            for exp, a in ((2.0, glow_a // 2), (1.0, glow_a)):
                gp = QPainterPath()
                gr = r.adjusted(-exp, -exp + 0.8, exp, exp + 1.4)
                gp.addRoundedRect(gr, rad + exp, rad + exp)
                p.setPen(QPen(QColor(0, 122, 255, a), 1.3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(gp)

            # 液态蓝宝石主体渐变
            body = QLinearGradient(r.left(), r.top(), r.left(), r.bottom())
            if pressed:
                body.setColorAt(0.0, QColor(0, 81, 213, 244))
                body.setColorAt(1.0, QColor(0, 63, 168, 248))
            elif self._hovered:
                body.setColorAt(0.0, QColor(96, 178, 255, 244))
                body.setColorAt(0.45, QColor(14, 130, 255, 242))
                body.setColorAt(1.0, QColor(0, 92, 232, 246))
            else:
                body.setColorAt(0.0, QColor(77, 166, 255, 236))
                body.setColorAt(0.46, QColor(10, 122, 255, 234))
                body.setColorAt(1.0, QColor(0, 85, 224, 240))
            p.fillPath(path, body)

            # 内部顶部镜面高光与底部青蓝焦散回光
            p.save()
            p.setClipPath(path)
            top_gloss = QRadialGradient(
                QPointF(r.center().x(), r.top() - r.height() * 0.25),
                max(100.0, r.width() * 0.55),
            )
            top_gloss.setColorAt(0.0, QColor(255, 255, 255, 96 if not pressed else 48))
            top_gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillPath(path, top_gloss)

            bot_caustic = QRadialGradient(
                QPointF(r.center().x(), r.bottom() + r.height() * 0.30),
                max(90.0, r.width() * 0.45),
            )
            bot_caustic.setColorAt(0.0, QColor(125, 211, 252, 72))
            bot_caustic.setColorAt(1.0, QColor(125, 211, 252, 0))
            p.fillPath(path, bot_caustic)

            inner = r.adjusted(1.3, 1.3, -1.3, -1.3)
            ip = QPainterPath()
            ip.addRoundedRect(inner, max(2.0, rad - 1.3), max(2.0, rad - 1.3))
            p.setPen(QPen(QColor(255, 255, 255, 82), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(ip)
            p.restore()

            # 135° 玻璃高光斜切边框
            rim = QLinearGradient(r.topLeft(), r.bottomRight())
            rim.setColorAt(0.00, QColor(255, 255, 255, 235))
            rim.setColorAt(0.45, QColor(255, 255, 255, 55))
            rim.setColorAt(1.00, QColor(147, 197, 253, 180))
            p.setPen(QPen(rim, 1.35))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

            text_color = QColor("#FFFFFF")
            icon_mode = QIcon.Mode.Normal
        else:
            # 禁用态：半透明冰雾玻璃胶囊
            dis_body = QLinearGradient(r.left(), r.top(), r.left(), r.bottom())
            dis_body.setColorAt(0.0, QColor(255, 255, 255, 96))
            dis_body.setColorAt(1.0, QColor(226, 236, 248, 76))
            p.fillPath(path, dis_body)

            rim = QLinearGradient(r.topLeft(), r.bottomRight())
            rim.setColorAt(0.0, QColor(255, 255, 255, 210))
            rim.setColorAt(0.5, QColor(255, 255, 255, 65))
            rim.setColorAt(1.0, QColor(255, 255, 255, 160))
            p.setPen(QPen(rim, 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

            text_color = QColor("#334155")
            icon_mode = QIcon.Mode.Disabled

        # 居中绘制矢量图标 + 粗体文字
        font = QFont(self.font())
        font.setPixelSize(15)
        font.setBold(True)
        p.setFont(font)
        fm = p.fontMetrics()
        label = self.text().strip()
        text_w = fm.horizontalAdvance(label)
        ico = self.icon()
        has_ico = not ico.isNull()
        isz = self.iconSize()
        iw = isz.width() if has_ico else 0
        ih = isz.height() if has_ico else 0
        gap = 8 if (has_ico and label) else 0
        total_w = iw + gap + text_w
        start_x = r.center().x() - total_w / 2.0

        if has_ico:
            pm = ico.pixmap(isz, icon_mode)
            iy = r.center().y() - ih / 2.0
            p.drawPixmap(QRectF(start_x, iy, float(iw), float(ih)), pm, QRectF(0, 0, pm.width(), pm.height()))
            start_x += iw + gap

        p.setPen(text_color)
        p.drawText(
            QRectF(start_x, r.top(), float(text_w + 4), r.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            label,
        )
        p.end()


def make_rounded_pixmap(png_bytes: Optional[bytes], size: int = 68, radius: int = 15) -> QPixmap:
    """将 PNG 字节流渲染为抗锯齿圆角 QPixmap；缺失时绘制清爽渐变占位图标。"""
    canvas = QPixmap(size, size)
    canvas.fill(Qt.GlobalColor.transparent)

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    clip = QPainterPath()
    clip.addRoundedRect(0.0, 0.0, float(size), float(size), float(radius), float(radius))
    painter.setClipPath(clip)

    loaded = False
    if png_bytes:
        src = QPixmap()
        if src.loadFromData(png_bytes):
            scaled = src.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (size - scaled.width()) // 2
            y = (size - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
            loaded = True

    if not loaded:
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0.0, QColor("#E0ECFF"))
        grad.setColorAt(1.0, QColor("#D6E4FF"))
        painter.fillRect(0, 0, size, size, grad)
        painter.setPen(QColor("#1D4ED8"))
        font = painter.font()
        font.setPixelSize(max(13, int(size * 0.30)))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(canvas.rect(), Qt.AlignmentFlag.AlignCenter, "IPA")

    painter.setClipping(False)
    painter.setPen(QPen(QColor(15, 23, 42, 22), 1.0))
    painter.drawPath(clip)
    painter.end()
    return canvas


def load_icon_file_pixmap(icon_path: str, size: int = 44, radius: int = 11) -> QPixmap:
    raw = None
    if icon_path and Path(icon_path).is_file():
        try:
            raw = Path(icon_path).read_bytes()
        except Exception:
            raw = None
    return make_rounded_pixmap(raw, size=size, radius=radius)


def _format_local_short_time(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%m-%d %H:%M")
    except Exception:
        return ""


class BrandLogoWidget(QWidget):
    """自绘 42×42 现代蓝紫渐变圆角品牌 Logo（闪电 + 循环续签弧线）。"""

    def __init__(self, size: int = 42, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        s = float(min(self.width(), self.height()))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#007AFF"))
        grad.setColorAt(0.65, QColor("#2563EB"))
        grad.setColorAt(1.0, QColor("#4F46E5"))

        bg_path = QPainterPath()
        bg_path.addRoundedRect(QRectF(0.5, 0.5, s - 1, s - 1), s * 0.27, s * 0.27)
        p.fillPath(bg_path, grad)

        # 轻微高光描边
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.0))
        p.drawPath(bg_path)

        # 循环续签外弧
        arc_pen = QPen(QColor(255, 255, 255, 195), max(1.8, s * 0.055), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(arc_pen)
        arc_rect = QRectF(s * 0.17, s * 0.17, s * 0.66, s * 0.66)
        p.drawArc(arc_rect, 35 * 16, 255 * 16)

        # 中心白色闪电
        bolt = QPolygonF(
            [
                QPointF(s * 0.54, s * 0.26),
                QPointF(s * 0.36, s * 0.54),
                QPointF(s * 0.50, s * 0.54),
                QPointF(s * 0.46, s * 0.75),
                QPointF(s * 0.65, s * 0.47),
                QPointF(s * 0.51, s * 0.47),
            ]
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawPolygon(bolt)
        p.end()


class StatusIconBadge(QWidget):
    """自绘 iOS 18 半透明玻璃状态徽章图标（kind: 'phone' | 'shield'；state: 'ok' | 'warn' | 'off'）。"""

    _PALETTE = {
        "ok": (QColor(209, 250, 229, 175), QColor(167, 243, 208, 125), "#059669"),
        "warn": (QColor(254, 243, 199, 185), QColor(253, 230, 138, 130), "#D97706"),
        "off": (QColor(254, 226, 226, 180), QColor(254, 202, 202, 125), "#DC2626"),
    }

    def __init__(self, kind: str = "phone", state: str = "off", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._kind = kind
        self._state = state
        self.setFixedSize(40, 40)

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def paintEvent(self, event) -> None:
        top_col, bot_col, fg_hex = self._PALETTE.get(self._state, self._PALETTE["off"])
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        bg_rect = QRectF(0.8, 0.8, 38.4, 38.4)
        bg = QPainterPath()
        bg.addRoundedRect(bg_rect, 12, 12)
        grad = QLinearGradient(bg_rect.topLeft(), bg_rect.bottomRight())
        grad.setColorAt(0.0, top_col)
        grad.setColorAt(1.0, bot_col)
        p.fillPath(bg, grad)

        rim = QLinearGradient(bg_rect.topLeft(), bg_rect.bottomRight())
        rim.setColorAt(0.0, QColor(255, 255, 255, 235))
        rim.setColorAt(1.0, QColor(255, 255, 255, 80))
        p.setPen(QPen(rim, 1.1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(bg)

        pen = QPen(QColor(fg_hex), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        if self._kind == "phone":
            # 简洁 iPhone 轮廓
            p.drawRoundedRect(QRectF(13.5, 9.5, 13.0, 21.0), 3.0, 3.0)
            p.drawLine(QPointF(18.0, 27.0), QPointF(22.0, 27.0))
        else:
            # 简洁安全盾牌轮廓 + 内部对勾/横线
            shield = QPainterPath()
            shield.moveTo(20, 9.5)
            shield.lineTo(29, 13.0)
            shield.lineTo(29, 19.5)
            shield.quadTo(29, 26.5, 20, 30.5)
            shield.quadTo(11, 26.5, 11, 19.5)
            shield.lineTo(11, 13.0)
            shield.closeSubpath()
            p.drawPath(shield)
            if self._state == "ok":
                p.drawLine(QPointF(16.2, 19.8), QPointF(19.0, 22.6))
                p.drawLine(QPointF(19.0, 22.6), QPointF(24.0, 17.2))
            else:
                p.drawLine(QPointF(20.0, 15.8), QPointF(20.0, 20.8))
                p.drawPoint(QPointF(20.0, 24.0))

        # 右下角小状态点
        p.setPen(QPen(QColor("#FFFFFF"), 1.6))
        p.setBrush(QColor(fg_hex))
        p.drawEllipse(QRectF(29.0, 29.0, 9.5, 9.5))
        p.end()


class _DropIllustration(QWidget):
    """IPA 空状态矢量上传图标。"""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(48, 48)

    def sizeHint(self) -> QSize:
        return QSize(48, 48)

    def minimumSizeHint(self) -> QSize:
        return QSize(48, 48)

    def paintEvent(self, event) -> None:
        s = float(min(self.width(), self.height()))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#E8F2FF"))
        grad.setColorAt(1.0, QColor("#DCE8FF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(QRectF(2, 2, s - 4, s - 4))

        pen = QPen(QColor("#007AFF"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # 托盘
        p.drawLine(QPointF(s * 0.30, s * 0.60), QPointF(s * 0.30, s * 0.68))
        p.drawLine(QPointF(s * 0.30, s * 0.68), QPointF(s * 0.70, s * 0.68))
        p.drawLine(QPointF(s * 0.70, s * 0.68), QPointF(s * 0.70, s * 0.60))
        # 向上箭头
        p.drawLine(QPointF(s * 0.50, s * 0.56), QPointF(s * 0.50, s * 0.28))
        p.drawLine(QPointF(s * 0.39, s * 0.40), QPointF(s * 0.50, s * 0.28))
        p.drawLine(QPointF(s * 0.61, s * 0.40), QPointF(s * 0.50, s * 0.28))
        p.end()


class SegmentedModeBar(QFrame):
    """苹果风格分段式滑块选择器（安装模式 / 仅导出模式）。"""

    mode_changed = Signal(bool)  # True = USB 安装模式, False = 仅导出 IPA

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("SegmentedBar")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)

        self._btn_install = QPushButton("USB 覆盖安装到 iPhone（推荐）")
        self._btn_install.setObjectName("SegmentBtn")
        self._btn_install.setCheckable(True)
        self._btn_install.setChecked(True)
        self._btn_install.setCursor(Qt.CursorShape.PointingHandCursor)

        self._btn_export = QPushButton("仅重签名并导出 IPA")
        self._btn_export.setObjectName("SegmentBtn")
        self._btn_export.setCheckable(True)
        self._btn_export.setCursor(Qt.CursorShape.PointingHandCursor)

        self._group.addButton(self._btn_install)
        self._group.addButton(self._btn_export)

        self._btn_install.toggled.connect(lambda checked: self.mode_changed.emit(checked))

        layout.addWidget(self._btn_install, 1)
        layout.addWidget(self._btn_export, 1)

    def is_install_mode(self) -> bool:
        return self._btn_install.isChecked()

    def set_install_mode(self, install: bool) -> None:
        if install:
            self._btn_install.setChecked(True)
        else:
            self._btn_export.setChecked(True)


class ConnectedStepper(QWidget):
    """自绘连线式四步进度节点条（带翠绿完成对勾与蓝色进行中光环）。"""

    STEPS = ["验证凭证", "申请证书", "离线重签", "安装完成"]

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._active_idx = -1
        self._finished = False
        self.setFixedHeight(52)

    def reset(self) -> None:
        self._active_idx = -1
        self._finished = False
        self.update()

    def set_stage(self, active_idx: int, finished: bool = False) -> None:
        self._active_idx = active_idx
        self._finished = finished
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        n = len(self.STEPS)
        margin_x = 58.0
        w = max(120.0, float(self.width()) - margin_x * 2)
        step_dx = w / (n - 1) if n > 1 else 0.0
        cy = 15.0
        r = 10.0

        centers = [margin_x + i * step_dx for i in range(n)]

        # 1) 连接线
        for i in range(n - 1):
            x1 = centers[i] + r + 3
            x2 = centers[i + 1] - r - 3
            done_seg = self._finished or (self._active_idx > i)
            line_color = QColor("#10B981") if done_seg else QColor(100, 116, 139, 130)
            p.setPen(QPen(line_color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x1, cy), QPointF(x2, cy))

        # 2) 节点与文字
        font_num = QFont("Microsoft YaHei UI", 8)
        font_num.setBold(True)
        font_lbl = QFont("Microsoft YaHei UI", 9)

        for i, label in enumerate(self.STEPS):
            cx = centers[i]
            is_done = self._finished or (self._active_idx > i)
            is_active = (not self._finished) and (self._active_idx == i)

            if is_done:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#10B981"))
                p.drawEllipse(QPointF(cx, cy), r, r)
                # 白色对勾
                check_pen = QPen(QColor("#FFFFFF"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                p.setPen(check_pen)
                p.drawLine(QPointF(cx - 4.0, cy + 0.2), QPointF(cx - 1.2, cy + 3.2))
                p.drawLine(QPointF(cx - 1.2, cy + 3.2), QPointF(cx + 4.3, cy - 2.8))
                lbl_color = QColor("#047857")
                font_lbl.setBold(True)
            elif is_active:
                # 蓝色柔和外环
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 122, 255, 42))
                p.drawEllipse(QPointF(cx, cy), r + 4.2, r + 4.2)
                p.setBrush(QColor("#007AFF"))
                p.drawEllipse(QPointF(cx, cy), r, r)
                p.setPen(QColor("#FFFFFF"))
                p.setFont(font_num)
                p.drawText(QRectF(cx - r, cy - r, r * 2, r * 2), Qt.AlignmentFlag.AlignCenter, str(i + 1))
                lbl_color = QColor("#1D4ED8")
                font_lbl.setBold(True)
            else:
                p.setPen(QPen(QColor(148, 163, 184, 160), 1.6))
                p.setBrush(QColor(255, 255, 255, 145))
                p.drawEllipse(QPointF(cx, cy), r, r)
                p.setPen(QColor("#475569"))
                p.setFont(font_num)
                p.drawText(QRectF(cx - r, cy - r, r * 2, r * 2), Qt.AlignmentFlag.AlignCenter, str(i + 1))
                lbl_color = QColor("#1E293B")
                font_lbl.setBold(False)

            p.setPen(lbl_color)
            p.setFont(font_lbl)
            p.drawText(QRectF(cx - 48, cy + r + 5, 96, 18), Qt.AlignmentFlag.AlignCenter, label)

        p.end()


class IpaDropCard(GlassCard):
    """支持拖拽或点击选择 .ipa 文件的 iOS 18 Liquid Glass 主卡片，内置可折叠高级选项。"""

    file_selected = Signal(str)
    cleared = Signal()
    custom_id_changed = Signal()
    adv_toggled = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(radius=18.0, alpha_top=116, alpha_bottom=82, hover_enabled=False, parent=parent)
        self.setObjectName("IpaDropCard")
        self.setAcceptDrops(True)
        self.setProperty("dragOver", "false")
        self.setProperty("hasFile", "false")
        self.setMinimumHeight(196)

        self._quick_load_path: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 16)

        # 空状态视图
        self._empty_widget = QWidget()
        empty_layout = QVBoxLayout(self._empty_widget)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setSpacing(6)

        illus = _DropIllustration()
        title_lbl = QLabel("拖拽 .ipa 文件到这里，或点击选择")
        title_lbl.setObjectName("DropTitle")
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hint_lbl = QLabel("支持未签名或已过期安装包 · 自动读取图标、版本与 Bundle ID")
        hint_lbl.setObjectName("DropHint")
        hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        pick_btn = QPushButton("选择 IPA 文件")
        pick_btn.setObjectName("SecondaryBlueBtn")
        pick_btn.setFixedHeight(32)
        pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pick_btn.clicked.connect(self._browse_file)

        # 最近使用快捷条
        self._quick_bar = QFrame()
        self._quick_bar.setObjectName("QuickLoadBar")
        self._quick_bar.setFixedHeight(32)
        qb_l = QHBoxLayout(self._quick_bar)
        qb_l.setContentsMargins(12, 0, 8, 0)
        qb_l.setSpacing(8)
        self._quick_lbl = QLabel("")
        self._quick_lbl.setStyleSheet("font-size: 12px; color: #1E3A8A; font-weight: 600;")
        quick_btn = QPushButton("一键载入")
        quick_btn.setObjectName("GhostButton")
        quick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quick_btn.clicked.connect(self._on_quick_load)
        qb_l.addWidget(self._quick_lbl, 1)
        qb_l.addWidget(quick_btn)
        self._quick_bar.setVisible(False)

        empty_layout.addStretch(1)
        empty_layout.addWidget(illus, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(title_lbl)
        empty_layout.addWidget(hint_lbl)
        empty_layout.addWidget(pick_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(2)
        empty_layout.addWidget(self._quick_bar)
        empty_layout.addStretch(1)

        # 已加载状态视图
        self._loaded_widget = QWidget()
        loaded_layout = QHBoxLayout(self._loaded_widget)
        loaded_layout.setContentsMargins(0, 0, 0, 0)
        loaded_layout.setSpacing(18)

        self._app_icon_lbl = QLabel()
        self._app_icon_lbl.setFixedSize(76, 76)
        loaded_layout.addWidget(self._app_icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        info_col = QVBoxLayout()
        info_col.setSpacing(7)

        name_row = QHBoxLayout()
        name_row.setSpacing(9)
        self._app_name_lbl = QLabel("")
        self._app_name_lbl.setObjectName("IpaAppName")
        self._keep_tag = QLabel("覆盖安装 · 保留数据")
        self._keep_tag.setObjectName("KeepDataTag")
        name_row.addWidget(self._app_name_lbl)
        name_row.addWidget(self._keep_tag)
        name_row.addStretch()

        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self._ver_chip = QLabel("")
        self._ver_chip.setObjectName("MetaChip")
        self._size_chip = QLabel("")
        self._size_chip.setObjectName("MetaChip")
        self._os_chip = QLabel("")
        self._os_chip.setObjectName("MetaChip")
        chips_row.addWidget(self._ver_chip)
        chips_row.addWidget(self._size_chip)
        chips_row.addWidget(self._os_chip)
        chips_row.addStretch()

        self._bundle_lbl = QLabel("")
        self._bundle_lbl.setObjectName("BundleChip")
        self._bundle_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self._path_lbl = QLabel("")
        self._path_lbl.setStyleSheet("font-size: 11px; color: #1E293B;")

        info_col.addLayout(name_row)
        info_col.addLayout(chips_row)
        info_col.addWidget(self._bundle_lbl)
        info_col.addWidget(self._path_lbl)
        loaded_layout.addLayout(info_col, 1)

        actions_col = QVBoxLayout()
        actions_col.setSpacing(6)
        actions_col.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        change_btn = QPushButton("更换 IPA")
        change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        change_btn.clicked.connect(self._browse_file)

        sub_actions = QHBoxLayout()
        sub_actions.setContentsMargins(0, 0, 0, 0)
        sub_actions.setSpacing(4)
        self._adv_btn = QPushButton("高级 ▾")
        self._adv_btn.setObjectName("GhostButton")
        self._adv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._adv_btn.clicked.connect(self._toggle_adv)

        clear_btn = QPushButton("清除")
        clear_btn.setObjectName("GhostButton")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self.clear_ipa)

        sub_actions.addWidget(self._adv_btn)
        sub_actions.addWidget(clear_btn)

        actions_col.addWidget(change_btn)
        actions_col.addLayout(sub_actions)
        loaded_layout.addLayout(actions_col)

        # 内置可折叠高级选项（自定义 Bundle ID / 桌面名称）
        self._adv_widget = QWidget()
        self._adv_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        adv_l = QHBoxLayout(self._adv_widget)
        adv_l.setContentsMargins(2, 8, 2, 0)
        adv_l.setSpacing(12)

        id_col = QVBoxLayout()
        id_col.setSpacing(3)
        id_lbl = QLabel("自定义 Bundle ID（留空自动固定保留数据）")
        id_lbl.setStyleSheet("font-size: 11px; color: #1E293B; font-weight: 600;")
        self._custom_id_edit = QLineEdit()
        self._custom_id_edit.setPlaceholderText("例如 com.example.app.TEAMID（通常无需修改）")
        self._custom_id_edit.textChanged.connect(lambda _t: self.custom_id_changed.emit())
        id_col.addWidget(id_lbl)
        id_col.addWidget(self._custom_id_edit)

        name_col = QVBoxLayout()
        name_col.setSpacing(3)
        name_lbl = QLabel("自定义桌面显示名称（可选）")
        name_lbl.setStyleSheet("font-size: 11px; color: #1E293B; font-weight: 600;")
        self._custom_name_edit = QLineEdit()
        self._custom_name_edit.setPlaceholderText("留空保持原应用名称")
        name_col.addWidget(name_lbl)
        name_col.addWidget(self._custom_name_edit)

        adv_l.addLayout(id_col, 3)
        adv_l.addLayout(name_col, 2)
        self._adv_widget.setVisible(False)

        root.addWidget(self._empty_widget)
        root.addWidget(self._loaded_widget)
        root.addWidget(self._adv_widget)
        self._loaded_widget.setVisible(False)

    def custom_bundle_id(self) -> str:
        return self._custom_id_edit.text().strip()

    def custom_app_name(self) -> str:
        return self._custom_name_edit.text().strip()

    def reset_custom_fields(self) -> None:
        self._custom_id_edit.setText("")
        self._custom_name_edit.setText("")

    def _toggle_adv(self) -> None:
        if self.property("hasFile") != "true":
            return
        vis = not self._adv_widget.isVisible()
        self._adv_widget.setVisible(vis)
        self._adv_btn.setText("高级 ▴" if vis else "高级 ▾")
        self.updateGeometry()
        self.adv_toggled.emit(vis)

    def set_recent_quick_load(self, app_name: str, ipa_path: str) -> None:
        if ipa_path and Path(ipa_path).is_file():
            self._quick_load_path = ipa_path
            self._quick_lbl.setText(f"上次使用：{app_name}")
            self._quick_bar.setVisible(True)
        else:
            self._quick_load_path = ""
            self._quick_bar.setVisible(False)

    def _on_quick_load(self) -> None:
        if self._quick_load_path and Path(self._quick_load_path).is_file():
            self.file_selected.emit(self._quick_load_path)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        is_drag = self.property("dragOver") == "true"
        has_file = self.property("hasFile") == "true"

        if is_drag:
            self._paint_glass_surface(
                p,
                rect,
                QColor(219, 237, 255, 148),
                QColor(200, 228, 255, 118),
                QColor(255, 255, 255, 238),
                QColor(0, 122, 255, 120),
                self._glass_radius,
            )
            dash_rect = rect.adjusted(6.5, 6.0, -6.5, -7.0)
            dash_pen = QPen(QColor("#007AFF"), 1.8, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap)
            p.setPen(dash_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(dash_rect, self._glass_radius - 4.0, self._glass_radius - 4.0)
        elif has_file:
            self._paint_glass_surface(
                p,
                rect,
                QColor(255, 255, 255, 118),
                QColor(244, 249, 255, 84),
                QColor(255, 255, 255, 222),
                QColor(15, 23, 42, 30),
                self._glass_radius,
            )
        else:
            self._paint_glass_surface(
                p,
                rect,
                QColor(255, 255, 255, 96),
                QColor(240, 247, 255, 68),
                QColor(255, 255, 255, 206),
                QColor(59, 130, 246, 46),
                self._glass_radius,
            )
            dash_rect = rect.adjusted(6.5, 6.0, -6.5, -7.0)
            dash_pen = QPen(QColor(37, 99, 235, 160), 1.5, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap)
            p.setPen(dash_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(dash_rect, self._glass_radius - 4.0, self._glass_radius - 4.0)
        p.end()

    def _repolish(self) -> None:
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择要签名的 iPhone 应用 (.ipa)",
            "",
            "iOS 应用安装包 (*.ipa);;所有文件 (*.*)",
        )
        if path:
            self.file_selected.emit(path)

    def set_ipa_info(
        self,
        info: IpaInfo,
        target_bundle_id: str,
        is_install_mode: bool = True,
        is_renewal: bool = False,
    ) -> None:
        self._app_icon_lbl.setPixmap(make_rounded_pixmap(info.icon_png_bytes, size=76, radius=17))
        self._app_name_lbl.setText(info.app_name)
        self._ver_chip.setText(f"v{info.version_text}")
        self._size_chip.setText(info.file_size_text)
        if info.min_os_version:
            self._os_chip.setText(f"iOS {info.min_os_version}+")
            self._os_chip.setVisible(True)
        else:
            self._os_chip.setVisible(False)

        self.update_target_bundle_display(
            info.bundle_id, target_bundle_id, is_install_mode, is_renewal=is_renewal
        )

        display_path = info.ipa_path
        if len(display_path) > 76:
            display_path = display_path[:26] + " … " + display_path[-46:]
        self._path_lbl.setText(display_path)
        self._path_lbl.setToolTip(info.ipa_path)

        self._empty_widget.setVisible(False)
        self._loaded_widget.setVisible(True)
        self.setProperty("hasFile", "true")
        self.setMinimumHeight(144)
        self.updateGeometry()
        self._repolish()

    def update_target_bundle_display(
        self,
        orig_bundle_id: str,
        target_bundle_id: str,
        is_install_mode: bool,
        is_renewal: bool = False,
    ) -> None:
        target = target_bundle_id or orig_bundle_id or "未指定"
        if target_bundle_id and target_bundle_id != orig_bundle_id and orig_bundle_id:
            self._bundle_lbl.setText(f"ID: {target}  (原 {orig_bundle_id})")
        else:
            self._bundle_lbl.setText(f"ID: {target}")

        if is_install_mode and is_renewal:
            self._keep_tag.setText("✓ 历史已签 · 覆盖续签保留数据")
            self._keep_tag.setObjectName("KeepDataTag")
        elif is_install_mode and not is_renewal:
            self._keep_tag.setText("✦ 首次下签 · 安装到手机")
            self._keep_tag.setObjectName("FirstSignTag")
        elif (not is_install_mode) and is_renewal:
            self._keep_tag.setText("↻ 历史已签 · 导出续签 IPA")
            self._keep_tag.setObjectName("WarnTag")
        else:
            self._keep_tag.setText("✦ 首次下签 · 导出已签 IPA")
            self._keep_tag.setObjectName("FirstSignTag")
        self.style().unpolish(self._keep_tag)
        self.style().polish(self._keep_tag)

    def clear_ipa(self) -> None:
        self._adv_widget.setVisible(False)
        self._adv_btn.setText("高级 ▾")
        self._loaded_widget.setVisible(False)
        self._empty_widget.setVisible(True)
        self.setProperty("hasFile", "false")
        self.setMinimumHeight(196)
        self.updateGeometry()
        self._repolish()
        self.cleared.emit()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.property("hasFile") == "false":
            self._browse_file()
            return
        super().mousePressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".ipa"):
                    self.setProperty("dragOver", "true")
                    self._repolish()
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.setProperty("dragOver", "false")
        self._repolish()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self.setProperty("dragOver", "false")
        self._repolish()
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if local.lower().endswith(".ipa"):
                    self.file_selected.emit(local)
                    event.acceptProposedAction()
                    return
        event.ignore()


class HistoryRowWidget(GlassCard):
    """最近续签历史应用毛玻璃卡片行（含 7 天寿命微进度条、本地时间、载入、删除与一键续签）。"""

    renew_clicked = Signal(object)  # RenewRecord
    load_clicked = Signal(object)  # RenewRecord
    delete_clicked = Signal(object)  # RenewRecord

    def __init__(self, record: RenewRecord, parent: Optional[QWidget] = None):
        super().__init__(radius=12.0, alpha_top=126, alpha_bottom=96, hover_enabled=True, parent=parent)
        self.record = record
        self.setObjectName("HistoryRow")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 10, 10)
        layout.setSpacing(12)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(44, 44)
        icon_lbl.setPixmap(load_icon_file_pixmap(record.icon_cache_path, size=44, radius=11))
        layout.addWidget(icon_lbl)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)

        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        title = QLabel(record.app_name)
        title.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")
        title_row.addWidget(title)
        if record.version:
            ver = QLabel(f"v{record.version}")
            ver.setObjectName("MetaChip")
            title_row.addWidget(ver)
        title_row.addStretch()

        sub_parts: list[str] = []
        ts = _format_local_short_time(record.renewed_at_iso)
        if ts:
            sub_parts.append(f"{ts} 续签")
        sub_parts.append(record.signed_bundle_id or record.orig_bundle_id)
        if not Path(record.ipa_path).is_file():
            sub_parts.append("原 IPA 已移动")
        sub = QLabel("  ·  ".join(sub_parts))
        sub.setStyleSheet("font-size: 11px; color: #1E293B;")
        sub.setToolTip(record.ipa_path)

        text_col.addLayout(title_row)
        text_col.addWidget(sub)
        layout.addLayout(text_col, 1)

        # 7 天寿命微进度条 + 徽章
        life_col = QVBoxLayout()
        life_col.setSpacing(4)
        life_col.setAlignment(Qt.AlignmentFlag.AlignCenter)

        badge_text, badge_state = record.remaining_badge
        badge = QLabel(badge_text)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if badge_state == "ok":
            badge.setObjectName("BadgeOk")
            bar_id = "LifeBarOk"
        elif badge_state == "warn":
            badge.setObjectName("BadgeWarn")
            bar_id = "LifeBarWarn"
        else:
            badge.setObjectName("BadgeExpired")
            bar_id = "LifeBarExpired"

        pct = max(0, min(100, int((record.days_left / 7.0) * 100)))
        life_bar = QProgressBar()
        life_bar.setObjectName(bar_id)
        life_bar.setRange(0, 100)
        life_bar.setValue(pct)
        life_bar.setTextVisible(False)

        life_col.addWidget(badge)
        life_col.addWidget(life_bar, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(life_col)

        load_btn = QPushButton("载入")
        load_btn.setObjectName("GhostButton")
        load_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        load_btn.clicked.connect(lambda: self.load_clicked.emit(self.record))
        layout.addWidget(load_btn)

        renew_btn = QPushButton(" 续签")
        renew_btn.setIcon(make_action_icon("renew", "#1D4ED8", 14))
        renew_btn.setIconSize(QSize(14, 14))
        renew_btn.setObjectName("SmallRenewButton")
        renew_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        renew_btn.clicked.connect(lambda: self.renew_clicked.emit(self.record))
        layout.addWidget(renew_btn)

        del_btn = QPushButton("×")
        del_btn.setObjectName("IconGhostBtn")
        del_btn.setToolTip("移除此条记录")
        del_btn.setFixedSize(26, 26)
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.clicked.connect(lambda: self.delete_clicked.emit(self.record))
        layout.addWidget(del_btn)
