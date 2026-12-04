"""统一 Lucide 风格线性矢量图标系统（基于 PySide6.QtSvg 高 DPI 渲染）。"""

from functools import lru_cache

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer

# 24x24 Lucide 线性图标 SVG 内部路径集合（统一 1.85 线宽）
_LUCIDE_PATHS: dict[str, str] = {
    "home": (
        '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>'
    ),
    "check-square": (
        '<rect x="3" y="3" width="18" height="18" rx="3"/>'
        '<path d="m9 12 2 2 4-4"/>'
    ),
    "sun": (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41'
        'M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>'
    ),
    "sticky-note": (
        '<path d="M16 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h9l7-7V5a2 2 0 0 0-2-2Z"/>'
        '<path d="M14 21v-5a2 2 0 0 1 2-2h5"/>'
    ),
    "monitor": (
        '<rect x="2" y="3" width="20" height="14" rx="2"/>'
        '<path d="M8 21h8M12 17v4"/>'
    ),
    "sparkles": (
        '<path d="m12 3-1.8 4.6L5.5 9.5l4.7 1.9L12 16l1.8-4.6 4.7-1.9-4.7-1.9Z"/>'
        '<path d="M5 18v3M3.5 19.5h3M19 4v2M18 5h2"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83'
        'l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0'
        'v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83'
        'l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4'
        'h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83'
        'l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0'
        'v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83'
        'l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4'
        'h-.09a1.65 1.65 0 0 0-1.51 1Z"/>'
    ),
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "bell": (
        '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/>'
        '<path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>'
    ),
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "refresh-cw": (
        '<path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>'
        '<path d="M3 3v5h5"/>'
        '<path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/>'
        '<path d="M16 16h5v5"/>'
    ),
    "edit-3": '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "trash-2": (
        '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/>'
        '<path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'
        '<path d="M10 11v6M14 11v6"/>'
    ),
    "pin": (
        '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16h14v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1Z"/>'
    ),
    "pin-off": (
        '<path d="M2 2l20 20"/>'
        '<path d="M12 17v5"/>'
        '<path d="M9 9v1.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16h11"/>'
        '<path d="M15 9.34V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H7.89"/>'
    ),
    "eye": (
        '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/>'
        '<circle cx="12" cy="12" r="3"/>'
    ),
    "eye-off": (
        '<path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c6.5 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/>'
        '<path d="M6.61 6.61A13.53 13.53 0 0 0 2 12s3.5 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/>'
        '<path d="m2 2 20 20"/>'
    ),
    "chevron-up": '<path d="m18 15-6-6-6 6"/>',
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "flag": '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><path d="M4 22v-7"/>',
    "calendar": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "user": '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "folder-open": '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/>',
    "inbox": '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
    "activity": '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    "cpu": '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/>',
    "arrow-right": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "move": '<path d="m5 9-3 3 3 3M9 5l3-3 3 3M15 19l-3 3-3-3M19 9l3 3-3 3M2 12h20M12 2v20"/>',
    "message-square": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "message-circle": '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    "send": '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    "zap": '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    "crop": '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>',
    "keyboard": (
        '<rect x="2" y="4" width="20" height="16" rx="2"/>'
        '<path d="M6 8h.01M10 8h.01M14 8h.01M18 8h.01M8 12h.01M12 12h.01M16 12h.01M7 16h10"/>'
    ),
}


@lru_cache(maxsize=256)
def lucide_pixmap(name: str, color: str = "#52525B", size: int = 16) -> QPixmap:
    """使用 QSvgRenderer 渲染 2x HiDPI 清晰的 Lucide 线性矢量图标。"""
    inner = _LUCIDE_PATHS.get(name, _LUCIDE_PATHS["check-square"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'
        f"{inner}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def lucide_icon(name: str, color: str = "#52525B", size: int = 16) -> QIcon:
    """返回指定颜色与尺寸的 Lucide QIcon。"""
    return QIcon(lucide_pixmap(name, color, size))


@lru_cache(maxsize=32)
def app_badge_pixmap(app_key: str, size: int = 34) -> QPixmap:
    """绘制软件监控页使用的克制矢量客户端图标徽章（不使用第三方商标或 Emoji）。"""
    palette = {
        "wechat": ("#ECFDF3", "#16A34A", "message-circle"),
        "qq": ("#EFF6FF", "#2563EB", "message-square"),
        "dingtalk": ("#F0F9FF", "#0284C7", "zap"),
        "feishu": ("#EEF0FE", "#5E6AD2", "send"),
    }
    bg, fg, icon_name = palette.get(app_key, ("#F3F4F6", "#52525B", "monitor"))

    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setBrush(QColor(bg))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(0, 0, size * scale, size * scale), 16, 16)

    icon_sz = int(size * 0.56)
    inner_pix = lucide_pixmap(icon_name, fg, icon_sz)
    offset = (size - icon_sz) / 2.0 * scale
    painter.drawPixmap(
        QRectF(offset, offset, icon_sz * scale, icon_sz * scale),
        inner_pix,
        QRectF(0, 0, inner_pix.width(), inner_pix.height()),
    )
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def create_app_icon(size: int = 64) -> QIcon:
    """绘制现代克制蓝紫色调的 DeskMind 应用与系统托盘图标。"""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor("#5E6AD2"))
    gradient.setColorAt(1.0, QColor("#4338CA"))
    painter.setBrush(gradient)
    painter.setPen(Qt.PenStyle.NoPen)
    margin = size * 0.05
    painter.drawRoundedRect(
        QRectF(margin, margin, size - margin * 2, size - margin * 2),
        size * 0.24,
        size * 0.24,
    )

    # 内部便签轮廓
    pad = size * 0.25
    note_rect = QRectF(pad, pad, size - pad * 2, size - pad * 2)
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawRoundedRect(note_rect, size * 0.08, size * 0.08)

    # 右上角折角
    fold = size * 0.14
    fold_poly = QPolygonF(
        [
            QPointF(note_rect.right() - fold, note_rect.top()),
            QPointF(note_rect.right(), note_rect.top() + fold),
            QPointF(note_rect.right() - fold, note_rect.top() + fold),
        ]
    )
    painter.setBrush(QColor("#C7D2FE"))
    painter.drawPolygon(fold_poly)

    # 任务线条
    painter.setPen(
        QPen(
            QColor("#4338CA"),
            max(2.0, size * 0.055),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
    )
    line_left = note_rect.left() + size * 0.08
    y1 = note_rect.top() + size * 0.20
    y2 = note_rect.top() + size * 0.34
    painter.drawLine(QPointF(line_left, y1), QPointF(note_rect.right() - size * 0.15, y1))
    painter.drawLine(QPointF(line_left, y2), QPointF(note_rect.right() - size * 0.11, y2))

    painter.end()
    return QIcon(pixmap)
