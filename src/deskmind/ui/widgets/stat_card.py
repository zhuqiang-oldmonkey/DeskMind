"""首页仪表盘统计卡片组件。"""

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class StatCard(QFrame):
    """带左侧强调色条的统计数字卡片。"""

    def __init__(
        self,
        title: str,
        accent_color: str,
        subtitle: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumHeight(104)

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 12, 16, 12)
        root_layout.setSpacing(14)

        accent_bar = QFrame(self)
        accent_bar.setFixedWidth(4)
        accent_bar.setStyleSheet(
            f"background-color: {accent_color}; border-radius: 2px;"
        )
        root_layout.addWidget(accent_bar)

        content_layout = QVBoxLayout()
        content_layout.setSpacing(4)

        self.title_label = QLabel(title, self)
        self.title_label.setStyleSheet("color: #94A3B8; font-size: 13px; font-weight: 500;")

        self.value_label = QLabel("0", self)
        self.value_label.setStyleSheet(
            f"color: #F8FAFC; font-size: 28px; font-weight: 700;"
        )

        self.subtitle_label = QLabel(subtitle, self)
        self.subtitle_label.setStyleSheet("color: #64748B; font-size: 11px;")

        content_layout.addWidget(self.title_label)
        content_layout.addWidget(self.value_label)
        content_layout.addWidget(self.subtitle_label)
        root_layout.addLayout(content_layout, 1)

    def set_value(self, value: int, subtitle: str | None = None) -> None:
        """更新统计数字与可选副标题。"""
        self.value_label.setText(str(value))
        if subtitle is not None:
            self.subtitle_label.setText(subtitle)
