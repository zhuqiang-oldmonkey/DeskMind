"""现代 Linear/macOS 风格药丸滑动开关控件。"""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QAbstractButton, QWidget

from deskmind.ui.tokens import LIGHT_TOKENS


class ToggleSwitch(QAbstractButton):
    """克制精致的胶囊滑动开关，替代传统方框复选框。"""

    def __init__(
        self,
        checked: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(36, 20)

    def sizeHint(self) -> QSize:
        return QSize(36, 20)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: ARG002
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        t = LIGHT_TOKENS
        if not self.isEnabled():
            track_color = QColor("#E5E7EB")
        elif self.isChecked():
            track_color = QColor(t.accent)
        else:
            track_color = QColor("#D1D5DB")

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = rect.height() / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(rect, radius, radius)

        thumb_d = self.height() - 4.0
        thumb_x = (self.width() - thumb_d - 2.0) if self.isChecked() else 2.0
        thumb_rect = QRectF(thumb_x, 2.0, thumb_d, thumb_d)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(thumb_rect)
        painter.end()
