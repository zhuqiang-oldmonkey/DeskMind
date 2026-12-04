"""Todoist + Linear 风格紧凑单行任务条目组件。"""

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from deskmind.models.task import Task, TaskPriority, TaskStatus
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.tokens import LIGHT_TOKENS, ROW_HEIGHT
from deskmind.utils.datetime_utils import format_display_time, is_overdue, is_today


def _priority_color(priority: TaskPriority) -> str:
    t = LIGHT_TOKENS
    return {
        TaskPriority.URGENT: t.priority_urgent,
        TaskPriority.HIGH: t.priority_high,
        TaskPriority.NORMAL: t.priority_normal,
        TaskPriority.LOW: t.priority_low,
    }[priority]


class TaskRowWidget(QFrame):
    """单行紧凑任务条：圆形完成按钮、标题、来源/分配人、旗标优先级、截止时间、悬停操作。"""

    clicked = Signal(int)
    double_clicked = Signal(int)
    toggle_complete_requested = Signal(int, bool)
    edit_requested = Signal(int)
    note_requested = Signal(int)
    delete_requested = Signal(int)

    def __init__(
        self,
        task: Task,
        compact: bool = False,
        show_hover_actions: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task = task
        self._compact = compact
        self._show_hover_actions = show_hover_actions
        self._selected = False
        self._hovered = False

        self.setFixedHeight(ROW_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._build_ui()
        self._apply_style()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        is_completed = self.task.status == TaskStatus.COMPLETED
        p_color = _priority_color(self.task.priority)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 10, 0)
        layout.setSpacing(10)

        # 左侧圆形勾选按钮（Todoist 交互）
        self.check_btn = QPushButton(self)
        self.check_btn.setFixedSize(18, 18)
        self.check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_btn.setToolTip("标记待处理" if is_completed else "标记已完成")
        if is_completed:
            self.check_btn.setStyleSheet(
                f"QPushButton {{ background-color: {t.success}; border: 1.5px solid {t.success}; "
                "border-radius: 9px; padding: 0px; }}"
            )
            self.check_btn.setIcon(lucide_icon("check", "#FFFFFF", 11))
            self.check_btn.setIconSize(QSize(11, 11))
        else:
            self.check_btn.setStyleSheet(
                f"QPushButton {{ background-color: transparent; border: 1.7px solid {p_color}; "
                "border-radius: 9px; padding: 0px; }}"
                f"QPushButton:hover {{ background-color: {t.accent_soft}; }}"
            )
        self.check_btn.clicked.connect(
            lambda: self.toggle_complete_requested.emit(self.task.id, not is_completed)
        )
        layout.addWidget(self.check_btn)

        # 任务标题（自动省略过长文本，永不挤压右侧元数据）
        self.title_label = QLabel(self.task.title, self)
        self.title_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.title_label.setMinimumWidth(120)
        if is_completed:
            self.title_label.setStyleSheet(
                f"color: {t.text_muted}; font-size: 13px; text-decoration: line-through; background: transparent;"
            )
        else:
            self.title_label.setStyleSheet(
                f"color: {t.text_primary}; font-size: 13px; font-weight: 500; background: transparent;"
            )
        layout.addWidget(self.title_label, 1)

        # 来源软件胶囊
        if not self._compact:
            source_lbl = QLabel(self.task.source_label, self)
            source_lbl.setFixedHeight(22)
            source_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            source_lbl.setStyleSheet(
                f"background-color: {t.bg_surface_subtle}; color: {t.text_secondary}; "
                "border-radius: 5px; padding: 0px 8px; font-size: 11px;"
            )
            layout.addWidget(source_lbl)

            if self.task.assigner:
                assigner_lbl = QLabel(self.task.assigner, self)
                assigner_lbl.setStyleSheet(
                    f"color: {t.text_muted}; font-size: 11px; padding: 0 2px; background: transparent;"
                )
                layout.addWidget(assigner_lbl)

        # 优先级旗标
        flag_wrap = QWidget(self)
        flag_wrap.setStyleSheet("background: transparent;")
        flag_layout = QHBoxLayout(flag_wrap)
        flag_layout.setContentsMargins(0, 0, 0, 0)
        flag_layout.setSpacing(4)
        flag_icon = QLabel(flag_wrap)
        flag_icon.setPixmap(lucide_pixmap("flag", p_color, 13))
        flag_text = QLabel(self.task.priority.label, flag_wrap)
        flag_text.setStyleSheet(
            f"color: {p_color}; font-size: 11px; font-weight: 600; background: transparent;"
        )
        flag_layout.addWidget(flag_icon)
        flag_layout.addWidget(flag_text)
        layout.addWidget(flag_wrap)

        # 截止时间语义标签
        due_text = self._format_due_badge()
        if due_text is not None:
            text, bg, fg = due_text
            due_lbl = QLabel(text, self)
            due_lbl.setFixedHeight(22)
            due_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            due_lbl.setStyleSheet(
                f"background-color: {bg}; color: {fg}; border-radius: 5px; "
                "padding: 0px 8px; font-size: 11px; font-weight: 500;"
            )
            layout.addWidget(due_lbl)

        # 悬停操作按钮区（默认隐藏，鼠标移入行时显示）
        if self._show_hover_actions:
            self.actions_bar = QWidget(self)
            self.actions_bar.setStyleSheet("background: transparent;")
            act_layout = QHBoxLayout(self.actions_bar)
            act_layout.setContentsMargins(2, 0, 0, 0)
            act_layout.setSpacing(2)

            self.note_btn = self._make_icon_btn("sticky-note", "贴到桌面便签", t.text_secondary)
            self.note_btn.clicked.connect(lambda: self.note_requested.emit(self.task.id))

            self.edit_btn = self._make_icon_btn("edit-3", "编辑任务", t.text_secondary)
            self.edit_btn.clicked.connect(lambda: self.edit_requested.emit(self.task.id))

            self.delete_btn = self._make_icon_btn("trash-2", "删除任务", t.danger)
            self.delete_btn.clicked.connect(lambda: self.delete_requested.emit(self.task.id))

            act_layout.addWidget(self.note_btn)
            act_layout.addWidget(self.edit_btn)
            act_layout.addWidget(self.delete_btn)
            self.actions_bar.setVisible(False)
            layout.addWidget(self.actions_bar)
        else:
            self.actions_bar = None

    def _make_icon_btn(self, icon_name: str, tooltip: str, color: str) -> QPushButton:
        btn = QPushButton(self)
        btn.setObjectName("GhostButton")
        btn.setFixedSize(26, 26)
        btn.setIcon(lucide_icon(icon_name, color, 14))
        btn.setIconSize(QSize(14, 14))
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def _format_due_badge(self) -> tuple[str, str, str] | None:
        t = LIGHT_TOKENS
        if not self.task.due_at:
            return None
        is_open = self.task.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)
        display = format_display_time(self.task.due_at, fallback="")
        if not display:
            return None
        short = display[5:]  # MM-DD HH:MM
        if is_overdue(self.task.due_at, is_open=is_open):
            return (f"逾期 {short}", t.danger_soft, t.danger)
        if is_today(self.task.due_at):
            return (f"今日 {display[11:]}", t.success_soft, t.success)
        return (short, t.bg_surface_subtle, t.text_secondary)

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
            self._apply_style()

    def _apply_style(self) -> None:
        t = LIGHT_TOKENS
        if self._selected:
            bg = t.bg_nav_active
        elif self._hovered:
            bg = t.bg_surface_hover
        else:
            bg = t.bg_surface
        self.setStyleSheet(
            f"TaskRowWidget {{ background-color: {bg}; border: none; "
            f"border-bottom: 1px solid {t.border_hairline}; }}"
        )

    def enterEvent(self, event: QEvent) -> None:
        self._hovered = True
        if self.actions_bar is not None:
            self.actions_bar.setVisible(True)
        self._apply_style()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hovered = False
        if self.actions_bar is not None:
            self.actions_bar.setVisible(False)
        self._apply_style()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.task.id)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.task.id)
        super().mouseDoubleClickEvent(event)
