"""多显示器、多 DPI 透明截图选区遮罩（PySide6 原生实现）。

设计特点：
- 为每个 QScreen 独立创建一个透明无边框顶置窗口，天然适配多显示器与混合 DPI 缩放。
- 遮罩层全程不预先截取整个桌面，仅使用透明遮罩完成交互选区。
- 鼠标自动切换为十字光标；左键拖动框选、松开立即进入局部内存截图与本地 OCR。
- 支持右键取消当前选区并立即重新框选，支持选区过小自动提示重选，支持 ESC 随时退出。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QScreen,
)
from PySide6.QtWidgets import QApplication, QWidget

from deskmind.ui.tokens import LIGHT_TOKENS

MIN_SELECTION_SIZE = 10


class _ScreenOverlayWindow(QWidget):
    """覆盖单个显示器的透明框选遮罩窗口。"""

    def __init__(
        self,
        coordinator: "ScreenshotOverlayCoordinator",
        screen: QScreen,
    ) -> None:
        super().__init__(None)
        self._coordinator = coordinator
        self._screen = screen
        self._screen_geom = screen.geometry()
        self._dpr = float(screen.devicePixelRatio() or 1.0)

        self.setWindowTitle("DeskMind 截图选区")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setGeometry(self._screen_geom)

    @property
    def screen_geometry(self) -> QRect:
        return self._screen_geom

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            # 右键清空当前框选，支持直接重新框选
            self._coordinator.reset_selection()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._coordinator.begin_selection(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._coordinator.is_dragging:
            self._coordinator.update_selection(event.globalPosition().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._coordinator.is_dragging:
            self._coordinator.finish_selection(event.globalPosition().toPoint())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._coordinator.cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()

        # 底层 1/255 极微透明填充，确保 Windows 不把透明区域穿透给下层窗口
        p.fillRect(0, 0, w, h, QColor(0, 0, 0, 1))

        global_sel = self._coordinator.current_selection_rect
        local_sel: QRect | None = None
        if global_sel is not None and not global_sel.isEmpty():
            mapped = global_sel.translated(-self._screen_geom.topLeft())
            inter = mapped.intersected(QRect(0, 0, w, h))
            if not inter.isEmpty():
                local_sel = inter

        # 绘制遮罩：选区外半透明深色，选区内保持清晰通透
        scrim = QColor(15, 23, 42, 92)
        if local_sel is None:
            p.fillRect(0, 0, w, h, scrim)
        else:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            path.addRect(QRectF(0, 0, w, h))
            path.addRect(QRectF(local_sel))
            p.fillPath(path, scrim)

            # 选区高对比边框与四角锚点
            accent = QColor(LIGHT_TOKENS.accent)
            border_pen = QPen(accent, 2.0)
            p.setPen(border_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(local_sel).adjusted(0.5, 0.5, -0.5, -0.5))

            # 四角白色小锚点
            p.setPen(QPen(accent, 1.2))
            p.setBrush(QColor("#FFFFFF"))
            hs = 6
            for cx, cy in (
                (local_sel.left(), local_sel.top()),
                (local_sel.right(), local_sel.top()),
                (local_sel.left(), local_sel.bottom()),
                (local_sel.right(), local_sel.bottom()),
            ):
                p.drawRect(cx - hs // 2, cy - hs // 2, hs, hs)

            # 尺寸与 DPI 实时浮窗标签
            phys_w = int(round(global_sel.width() * self._dpr))
            phys_h = int(round(global_sel.height() * self._dpr))
            hud_text = (
                f"{global_sel.width()} × {global_sel.height()} "
                f"({phys_w}×{phys_h}px · {int(round(self._dpr * 100))}% DPI)  "
                "松开识别 · 右键重选"
            )
            self._draw_pill(
                p,
                hud_text,
                anchor_x=local_sel.left(),
                anchor_y=local_sel.top() - 32 if local_sel.top() >= 40 else local_sel.bottom() + 8,
                max_w=w,
            )

        # 顶部居中操作引导条（未拖动时显示，或有重选提示时显示）
        if not self._coordinator.is_dragging:
            hint = self._coordinator.status_hint or (
                "DeskMind 快捷截图：拖动鼠标框选聊天消息区域 · 松开立即本地 OCR · 右键重选 · ESC 取消"
            )
            self._draw_centered_banner(p, hint, w)

        p.end()

    def _draw_pill(
        self,
        painter: QPainter,
        text: str,
        anchor_x: int,
        anchor_y: int,
        max_w: int,
    ) -> None:
        font = QFont("Microsoft YaHei UI", 9)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(text) + 18
        th = 24
        x = max(8, min(anchor_x, max_w - tw - 8))
        y = max(8, anchor_y)
        rect = QRectF(x, y, tw, th)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 23, 42, 215))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_centered_banner(self, painter: QPainter, text: str, screen_w: int) -> None:
        font = QFont("Microsoft YaHei UI", 10)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = min(screen_w - 32, fm.horizontalAdvance(text) + 32)
        th = 34
        rect = QRectF((screen_w - tw) / 2.0, 22.0, tw, th)
        painter.setPen(QPen(QColor(255, 255, 255, 45), 1.0))
        painter.setBrush(QColor(15, 23, 42, 210))
        painter.drawRoundedRect(rect, 9, 9)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class ScreenshotOverlayCoordinator(QObject):
    """协调所有显示器上的透明截图遮罩生命周期与选区事件。"""

    region_selected = Signal(QRect)
    cancelled = Signal()

    def __init__(
        self,
        settle_delay_ms: int = 35,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._settle_delay_ms = max(0, int(settle_delay_ms))
        self._overlays: list[_ScreenOverlayWindow] = []
        self._active = False
        self._dragging = False
        self._start_pos: QPoint | None = None
        self._end_pos: QPoint | None = None
        self._status_hint: str = ""

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def is_dragging(self) -> bool:
        return self._dragging

    @property
    def status_hint(self) -> str:
        return self._status_hint

    @property
    def overlays(self) -> list[_ScreenOverlayWindow]:
        return list(self._overlays)

    @property
    def current_selection_rect(self) -> QRect | None:
        if self._start_pos is None or self._end_pos is None:
            return None
        return QRect(self._start_pos, self._end_pos).normalized()

    def start(self, screens: list[QScreen] | None = None) -> bool:
        """在所有可用显示器上展示透明截图选区遮罩。"""
        if self._active:
            return False

        target_screens = screens if screens is not None else list(QApplication.screens())
        if not target_screens:
            return False

        self._active = True
        self._dragging = False
        self._start_pos = None
        self._end_pos = None
        self._status_hint = ""
        self._overlays = []

        for scr in target_screens:
            overlay = _ScreenOverlayWindow(self, scr)
            self._overlays.append(overlay)

        for overlay in self._overlays:
            overlay.show()
            overlay.raise_()

        # 激活主屏（或鼠标所在屏）遮罩以可靠接收 ESC 键盘事件
        primary = QApplication.primaryScreen()
        focus_overlay = self._overlays[0]
        if primary is not None:
            for ov in self._overlays:
                if ov.screen_geometry == primary.geometry():
                    focus_overlay = ov
                    break
        focus_overlay.activateWindow()
        focus_overlay.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        return True

    def begin_selection(self, global_pos: QPoint) -> None:
        if not self._active:
            return
        self._dragging = True
        self._start_pos = global_pos
        self._end_pos = global_pos
        self._status_hint = ""
        self._repaint_all()

    def update_selection(self, global_pos: QPoint) -> None:
        if not self._active or not self._dragging:
            return
        self._end_pos = global_pos
        self._repaint_all()

    def reset_selection(self) -> None:
        """清除当前选区，保留遮罩以便用户立即重新框选。"""
        if not self._active:
            return
        self._dragging = False
        self._start_pos = None
        self._end_pos = None
        self._status_hint = "已清除选区，请重新拖动框选聊天消息区域（ESC 取消）"
        self._repaint_all()

    def finish_selection(self, global_pos: QPoint) -> None:
        if not self._active or not self._dragging:
            return
        self._end_pos = global_pos
        rect = self.current_selection_rect
        self._dragging = False

        if rect is None or rect.width() < MIN_SELECTION_SIZE or rect.height() < MIN_SELECTION_SIZE:
            # 误触或选区过小：保留遮罩并提示重新框选
            self._start_pos = None
            self._end_pos = None
            self._status_hint = "选区过小（需大于 10×10 像素），请重新拖动框选（ESC 取消）"
            self._repaint_all()
            return

        # 立即隐藏所有遮罩，等待 DWM 撤除透明层后再通知捕获该局部区域
        self._teardown_overlays()

        def _emit_selected() -> None:
            self.region_selected.emit(rect)

        if self._settle_delay_ms <= 0:
            _emit_selected()
        else:
            QTimer.singleShot(self._settle_delay_ms, _emit_selected)

    def cancel(self) -> None:
        """取消本次截图选区并关闭全部遮罩窗口。"""
        if not self._active:
            return
        self._teardown_overlays()
        self.cancelled.emit()

    def _repaint_all(self) -> None:
        for ov in self._overlays:
            ov.update()

    def _teardown_overlays(self) -> None:
        self._active = False
        self._dragging = False
        self._start_pos = None
        self._end_pos = None
        self._status_hint = ""
        for ov in self._overlays:
            try:
                ov.hide()
                ov.close()
                ov.deleteLater()
            except Exception:  # noqa: BLE001
                pass
        self._overlays.clear()
        qt_app = QApplication.instance()
        if qt_app is not None:
            qt_app.processEvents()
