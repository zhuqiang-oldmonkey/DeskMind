"""自定义全局快捷键编辑与实时冲突检测对话框。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deskmind.capture.hotkey import (
    DEFAULT_CAPTURE_HOTKEY,
    GlobalHotkeyManager,
    HotkeyCheckResult,
    HotkeyStatus,
    parse_hotkey_string,
    qt_key_event_to_hotkey_string,
)
from deskmind.ui.tokens import LIGHT_TOKENS


class _HotkeyCaptureEdit(QLineEdit):
    """捕获用户实际按下的组合键并输出标准快捷键文本。"""

    shortcut_captured = Signal(str)

    def __init__(self, initial_shortcut: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setPlaceholderText("请直接按下目标组合键（如 Ctrl+Alt+Q）")
        self.setText(initial_shortcut)
        self.setFixedHeight(40)
        t = LIGHT_TOKENS
        self.setStyleSheet(
            f"background-color: {t.bg_surface}; border: 2px solid {t.accent}; "
            f"border-radius: 8px; color: {t.text_primary}; font-size: 15px; font-weight: 700;"
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            super().keyPressEvent(event)
            return
        combo = qt_key_event_to_hotkey_string(event.key(), event.modifiers())
        if combo:
            self.setText(combo)
            self.shortcut_captured.emit(combo)
        event.accept()


class HotkeyEditDialog(QDialog):
    """供用户修改全局快捷截图组合键并即时检测冲突的对话框。"""

    def __init__(
        self,
        hotkey_manager: GlobalHotkeyManager,
        current_shortcut: str = DEFAULT_CAPTURE_HOTKEY,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._hotkey_manager = hotkey_manager
        self._candidate = current_shortcut or DEFAULT_CAPTURE_HOTKEY
        self._last_check: HotkeyCheckResult | None = None

        self.setWindowTitle("修改快捷截图快捷键")
        self.setMinimumWidth(440)
        self.setModal(True)

        self._build_ui()
        self._validate_and_probe(self._candidate)

    @property
    def selected_shortcut(self) -> str:
        return self._candidate

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        title = QLabel("设置全局快捷截图快捷键", self)
        title.setStyleSheet(f"color: {t.text_primary}; font-size: 15px; font-weight: 700;")
        sub = QLabel(
            "点击下方输入框并按下新组合键（普通按键需包含 Ctrl / Alt / Win，避免抢占其他软件输入）。",
            self,
        )
        sub.setWordWrap(True)
        sub.setObjectName("MutedLabel")

        self.capture_edit = _HotkeyCaptureEdit(self._candidate, self)
        self.capture_edit.shortcut_captured.connect(self._on_shortcut_captured)

        status_box = QFrame(self)
        status_box.setObjectName("SubtleCard")
        sb_layout = QVBoxLayout(status_box)
        sb_layout.setContentsMargins(12, 8, 12, 8)
        self.status_label = QLabel("", status_box)
        self.status_label.setWordWrap(True)
        sb_layout.addWidget(self.status_label)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(8)
        self.reset_btn = QPushButton(f"恢复默认 ({DEFAULT_CAPTURE_HOTKEY})", self)
        self.reset_btn.clicked.connect(self._reset_default)

        self.probe_btn = QPushButton("重新检测冲突", self)
        self.probe_btn.clicked.connect(lambda: self._validate_and_probe(self._candidate))

        quick_row.addWidget(self.reset_btn)
        quick_row.addWidget(self.probe_btn)
        quick_row.addStretch(1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.cancel_btn = QPushButton("取消", self)
        self.cancel_btn.clicked.connect(self.reject)

        self.confirm_btn = QPushButton("确定并应用", self)
        self.confirm_btn.setObjectName("PrimaryButton")
        self.confirm_btn.clicked.connect(self._on_confirm)

        foot.addWidget(self.cancel_btn)
        foot.addWidget(self.confirm_btn)

        root.addWidget(title)
        root.addWidget(sub)
        root.addWidget(self.capture_edit)
        root.addWidget(status_box)
        root.addLayout(quick_row)
        root.addLayout(foot)

    def _on_shortcut_captured(self, shortcut: str) -> None:
        self._candidate = shortcut
        self._validate_and_probe(shortcut)

    def _reset_default(self) -> None:
        self._candidate = DEFAULT_CAPTURE_HOTKEY
        self.capture_edit.setText(DEFAULT_CAPTURE_HOTKEY)
        self._validate_and_probe(DEFAULT_CAPTURE_HOTKEY)

    def _validate_and_probe(self, shortcut: str) -> None:
        t = LIGHT_TOKENS
        parsed, err = parse_hotkey_string(shortcut)
        if parsed is None:
            self._last_check = HotkeyCheckResult(
                ok=False,
                status=HotkeyStatus.INVALID,
                shortcut=shortcut,
                message=err,
            )
            self.status_label.setText(f"格式提示：{err}")
            self.status_label.setStyleSheet(f"color: {t.warning}; font-size: 12px;")
            self.confirm_btn.setEnabled(False)
            return

        self._candidate = parsed.display
        self.capture_edit.setText(parsed.display)
        res = self._hotkey_manager.test_hotkey(parsed.display)
        self._last_check = res
        if res.ok:
            self.status_label.setText(f"✓ {res.message}")
            self.status_label.setStyleSheet(f"color: {t.success}; font-size: 12px; font-weight: 600;")
            self.confirm_btn.setEnabled(True)
        else:
            self.status_label.setText(f"✕ {res.message}")
            self.status_label.setStyleSheet(f"color: {t.danger}; font-size: 12px; font-weight: 600;")
            self.confirm_btn.setEnabled(False)

    def _on_confirm(self) -> None:
        self._validate_and_probe(self._candidate)
        if self._last_check is not None and self._last_check.ok:
            self.accept()
