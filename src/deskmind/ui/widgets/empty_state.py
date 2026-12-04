"""精致紧凑的空状态提示组件。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from deskmind.ui.icons import lucide_pixmap
from deskmind.ui.tokens import LIGHT_TOKENS


class EmptyStateWidget(QFrame):
    """用于在列表或页面无数据时展示清晰引导，避免大片空白。"""

    action_clicked = Signal()

    def __init__(
        self,
        icon_name: str,
        title: str,
        subtitle: str,
        action_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setStyleSheet("QFrame { background: transparent; border: none; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 28, 20, 28)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_holder = QLabel(self)
        icon_holder.setFixedSize(40, 40)
        icon_holder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_holder.setStyleSheet(
            f"background-color: {LIGHT_TOKENS.bg_surface_subtle}; "
            f"border: 1px solid {LIGHT_TOKENS.border_hairline}; "
            "border-radius: 20px;"
        )
        icon_holder.setPixmap(lucide_pixmap(icon_name, LIGHT_TOKENS.text_muted, 18))

        title_lbl = QLabel(title, self)
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_lbl.setStyleSheet(
            f"color: {LIGHT_TOKENS.text_primary}; font-size: 13px; font-weight: 600;"
        )

        sub_lbl = QLabel(subtitle, self)
        sub_lbl.setWordWrap(True)
        sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub_lbl.setMaximumWidth(320)
        sub_lbl.setStyleSheet(
            f"color: {LIGHT_TOKENS.text_muted}; font-size: 12px;"
        )

        layout.addWidget(icon_holder, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(title_lbl)
        layout.addWidget(sub_lbl)

        if action_text:
            btn = QPushButton(action_text, self)
            btn.setObjectName("PrimaryButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(self.action_clicked.emit)
            layout.addSpacing(4)
            layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
