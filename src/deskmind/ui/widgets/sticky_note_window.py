"""独立桌面悬浮便签窗口组件（现代浅色 Sticky Notes 风格）。"""

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deskmind.models.note import StickyNoteWithTask
from deskmind.models.task import TaskPriority, TaskStatus
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.utils.datetime_utils import format_display_time, is_overdue


def _note_priority_color(priority: TaskPriority) -> str:
    t = LIGHT_TOKENS
    return {
        TaskPriority.URGENT: t.priority_urgent,
        TaskPriority.HIGH: t.priority_high,
        TaskPriority.NORMAL: t.priority_normal,
        TaskPriority.LOW: t.priority_low,
    }[priority]


class StickyNoteWindow(QWidget):
    """小巧精致、无边框、可拖动、可置顶、可收起且不抢占焦点的桌面悬浮便签。"""

    complete_requested = Signal(int)
    close_requested = Signal(int)
    position_changed = Signal(int, int, int)
    collapsed_changed = Signal(int, bool)

    def __init__(
        self,
        item: StickyNoteWithTask,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._item = item
        self._note_id = item.note.id
        self._task_id = item.task.id
        self._is_collapsed = item.note.is_collapsed
        self._always_on_top = item.note.always_on_top
        self._drag_offset: QPoint | None = None
        self._dragging = False

        # 无边框工具窗口 + 禁止抢占输入焦点
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._apply_window_flags(always_on_top=self._always_on_top, reshow=False)

        self.setFixedWidth(min(300, max(276, item.note.width)))
        self._build_ui()
        self.refresh_data(item)
        self.move(item.note.pos_x, item.note.pos_y)

    @property
    def note_id(self) -> int:
        return self._note_id

    @property
    def task_id(self) -> int:
        return self._task_id

    def _apply_window_flags(self, always_on_top: bool, reshow: bool = True) -> None:
        was_visible = self.isVisible()
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self._always_on_top = always_on_top
        self.setWindowFlags(flags)
        if reshow and was_visible:
            self.show()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 10)

        self.container = QFrame(self)
        self.container.setObjectName("StickyContainer")
        self.container.setStyleSheet(
            f"""
            QFrame#StickyContainer {{
                background-color: {t.bg_surface};
                border: 1px solid #DCE0E8;
                border-radius: 10px;
            }}
            """
        )

        # 克制的轻阴影，提升在桌面壁纸与浅色窗口上的立体层次
        shadow = QGraphicsDropShadowEffect(self.container)
        shadow.setBlurRadius(16)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(15, 23, 42, 34))
        self.container.setGraphicsEffect(shadow)
        outer.addWidget(self.container)

        container_layout = QVBoxLayout(self.container)
        container_layout.setContentsMargins(0, 8, 0, 10)
        container_layout.setSpacing(6)

        # 顶部 3px 克制优先级色条（内缩圆角，绝不越出边框）
        self.accent_strip = QFrame(self.container)
        self.accent_strip.setFixedHeight(3)
        self.accent_strip.setStyleSheet(
            f"background-color: {t.accent}; border-radius: 1px; margin: 0px 12px;"
        )
        container_layout.addWidget(self.accent_strip)

        # 精简顶部栏：优先级圆点 + 文字 + 置顶图标 + 折叠/关闭图标按钮
        header_widget = QWidget(self.container)
        header_widget.setStyleSheet("background: transparent;")
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(12, 2, 8, 0)
        header_layout.setSpacing(6)

        self.priority_dot = QFrame(header_widget)
        self.priority_dot.setFixedSize(7, 7)
        self.priority_dot.setStyleSheet(
            f"background-color: {t.accent}; border-radius: 3px;"
        )

        self.priority_label = QLabel("普通", header_widget)
        self.priority_label.setStyleSheet(
            f"color: {t.text_secondary}; font-size: 11px; font-weight: 600; background: transparent;"
        )

        self.pin_icon = QLabel(header_widget)
        self.pin_icon.setPixmap(lucide_pixmap("pin", t.accent, 12))
        self.pin_icon.setToolTip("始终置顶")

        self.collapse_btn = QPushButton(header_widget)
        self.collapse_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.collapse_btn.setFixedSize(22, 22)
        self.collapse_btn.setToolTip("收起/展开便签")
        self.collapse_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 5px; padding: 0px; }"
            f"QPushButton:hover {{ background-color: {t.bg_surface_subtle}; }}"
        )
        self.collapse_btn.clicked.connect(self._toggle_collapse)

        self.close_btn = QPushButton(header_widget)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setToolTip("关闭便签（任务保留）")
        self.close_btn.setIcon(lucide_icon("x", t.text_muted, 13))
        self.close_btn.setIconSize(QSize(13, 13))
        self.close_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 5px; padding: 0px; }"
            f"QPushButton:hover {{ background-color: {t.danger_soft}; }}"
        )
        self.close_btn.clicked.connect(lambda: self.close_requested.emit(self._note_id))

        header_layout.addWidget(self.priority_dot)
        header_layout.addWidget(self.priority_label)
        header_layout.addWidget(self.pin_icon)
        header_layout.addStretch(1)
        header_layout.addWidget(self.collapse_btn)
        header_layout.addWidget(self.close_btn)
        container_layout.addWidget(header_widget)

        # 突出任务标题
        self.title_label = QLabel(self.container)
        self.title_label.setWordWrap(True)
        self.title_label.setContentsMargins(12, 0, 12, 2)
        self.title_label.setStyleSheet(
            f"color: {t.text_primary}; font-size: 13px; font-weight: 700; background: transparent;"
        )
        container_layout.addWidget(self.title_label)

        # 可折叠详情主体
        self.body_widget = QWidget(self.container)
        self.body_widget.setStyleSheet("background: transparent;")
        body_layout = QVBoxLayout(self.body_widget)
        body_layout.setContentsMargins(12, 0, 12, 0)
        body_layout.setSpacing(6)

        self.desc_label = QLabel(self.body_widget)
        self.desc_label.setWordWrap(True)
        self.desc_label.setMaximumHeight(44)
        self.desc_label.setStyleSheet(
            f"color: {t.text_secondary}; font-size: 12px; background: transparent;"
        )
        body_layout.addWidget(self.desc_label)

        # 极细分割线
        divider = QFrame(self.body_widget)
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background-color: {t.border_hairline};")
        body_layout.addWidget(divider)

        # 截止时间与创建时间行
        due_row = QHBoxLayout()
        due_row.setSpacing(5)
        self.due_icon = QLabel(self.body_widget)
        self.due_icon.setPixmap(lucide_pixmap("calendar", t.text_muted, 12))
        self.due_label = QLabel(self.body_widget)
        self.due_label.setStyleSheet(f"color: {t.text_secondary}; font-size: 11px;")
        due_row.addWidget(self.due_icon)
        due_row.addWidget(self.due_label, 1)
        body_layout.addLayout(due_row)

        created_row = QHBoxLayout()
        created_row.setSpacing(5)
        created_icon = QLabel(self.body_widget)
        created_icon.setPixmap(lucide_pixmap("clock", t.text_muted, 12))
        self.created_label = QLabel(self.body_widget)
        self.created_label.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
        created_row.addWidget(created_icon)
        created_row.addWidget(self.created_label, 1)
        body_layout.addLayout(created_row)

        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 2, 0, 0)
        self.status_label = QLabel(self.body_widget)
        self.status_label.setStyleSheet(
            f"color: {t.text_muted}; font-size: 11px; background: transparent;"
        )

        self.complete_btn = QPushButton("完成", self.body_widget)
        self.complete_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.complete_btn.setFixedHeight(25)
        self.complete_btn.setIcon(lucide_icon("check", "#FFFFFF", 12))
        self.complete_btn.setIconSize(QSize(12, 12))
        self.complete_btn.setStyleSheet(
            f"QPushButton {{ background-color: {t.accent}; color: #FFFFFF; border: none; "
            "border-radius: 5px; padding: 2px 10px; font-size: 11px; font-weight: 600; }"
            f"QPushButton:hover {{ background-color: {t.accent_hover}; }}"
            f"QPushButton:disabled {{ background-color: {t.success_soft}; color: {t.success}; }}"
        )
        self.complete_btn.clicked.connect(
            lambda: self.complete_requested.emit(self._task_id)
        )

        footer_layout.addWidget(self.status_label)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self.complete_btn)
        body_layout.addLayout(footer_layout)

        container_layout.addWidget(self.body_widget)

    def refresh_data(self, item: StickyNoteWithTask) -> None:
        """刷新便签关联的任务信息、置顶属性与折叠状态。"""
        t = LIGHT_TOKENS
        self._item = item
        note = item.note
        task = item.task

        if note.always_on_top != self._always_on_top:
            self._apply_window_flags(note.always_on_top, reshow=True)

        self.pin_icon.setVisible(note.always_on_top)
        p_color = _note_priority_color(task.priority)
        self.accent_strip.setStyleSheet(
            f"background-color: {p_color}; border-radius: 1px; margin: 0px 12px;"
        )
        self.priority_dot.setStyleSheet(
            f"background-color: {p_color}; border-radius: 3px;"
        )
        self.priority_label.setText(f"{task.priority.label}优先级")
        self.priority_label.setStyleSheet(
            f"color: {p_color}; font-size: 11px; font-weight: 600; background: transparent;"
        )

        is_completed = task.status == TaskStatus.COMPLETED
        if is_completed:
            self.title_label.setStyleSheet(
                f"color: {t.text_muted}; font-size: 13px; font-weight: 600; "
                "text-decoration: line-through; background: transparent;"
            )
        else:
            self.title_label.setStyleSheet(
                f"color: {t.text_primary}; font-size: 13px; font-weight: 700; background: transparent;"
            )
        self.title_label.setText(task.title)

        desc = task.description.strip()
        if desc:
            self.desc_label.setText(desc if len(desc) <= 68 else f"{desc[:65]}...")
            self.desc_label.setVisible(True)
        else:
            self.desc_label.setVisible(False)

        is_open = task.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)
        overdue = is_overdue(task.due_at, is_open=is_open)
        due_text = format_display_time(task.due_at, fallback="未设置截止时间")
        if overdue:
            self.due_icon.setPixmap(lucide_pixmap("calendar", t.danger, 12))
            self.due_label.setText(f"逾期：{due_text}")
            self.due_label.setStyleSheet(f"color: {t.danger}; font-size: 11px; font-weight: 600;")
        else:
            self.due_icon.setPixmap(lucide_pixmap("calendar", t.text_muted, 12))
            self.due_label.setText(f"截止：{due_text}")
            self.due_label.setStyleSheet(f"color: {t.text_secondary}; font-size: 11px;")

        self.created_label.setText(
            f"创建：{format_display_time(task.created_at, fallback='-')}"
        )
        self.status_label.setText(f"{task.source_label} · {task.status.label}")
        self.complete_btn.setEnabled(not is_completed)
        if is_completed:
            self.complete_btn.setIcon(lucide_icon("check", t.success, 12))
            self.complete_btn.setText("已完成")
        else:
            self.complete_btn.setIcon(lucide_icon("check", "#FFFFFF", 12))
            self.complete_btn.setText("完成")

        self._apply_collapsed_state(note.is_collapsed)

    def set_always_on_top(self, always_on_top: bool) -> None:
        """动态更新置顶属性。"""
        self.pin_icon.setVisible(always_on_top)
        if always_on_top != self._always_on_top:
            self._apply_window_flags(always_on_top, reshow=True)

    def _apply_collapsed_state(self, collapsed: bool) -> None:
        self._is_collapsed = collapsed
        self.body_widget.setVisible(not collapsed)
        self.collapse_btn.setIcon(
            lucide_icon(
                "chevron-down" if collapsed else "chevron-up",
                LIGHT_TOKENS.text_secondary,
                14,
            )
        )
        self.collapse_btn.setIconSize(QSize(14, 14))
        self.adjustSize()

    def _toggle_collapse(self) -> None:
        next_state = not self._is_collapsed
        self._apply_collapsed_state(next_state)
        self.collapsed_changed.emit(self._note_id, next_state)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            self._dragging = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._drag_offset is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            target = event.globalPosition().toPoint() - self._drag_offset
            self.move(target)
            self._dragging = True
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            if self._dragging:
                self._dragging = False
                clamped = self._clamp_to_screen(self.pos())
                if clamped != self.pos():
                    self.move(clamped)
                self.position_changed.emit(self._note_id, clamped.x(), clamped.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _clamp_to_screen(self, pos: QPoint) -> QPoint:
        """确保便签不会被拖出可见桌面区域之外。"""
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is None:
            return pos
        avail = screen.availableGeometry()
        max_x = max(avail.left(), avail.right() - self.width())
        max_y = max(avail.top(), avail.bottom() - max(80, self.height()))
        x = min(max(pos.x(), avail.left()), max_x)
        y = min(max(pos.y(), avail.top()), max_y)
        return QPoint(x, y)
