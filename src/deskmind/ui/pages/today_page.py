"""今日待办页面（参考 TickTick 的今日视图与分时段任务组织）。"""

from datetime import datetime

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from deskmind.core.events import AppEventBus
from deskmind.models.task import Task, TaskCreate, TaskPriority, TaskStatus, TaskUpdate
from deskmind.services.task_service import TaskService
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.note_manager import StickyNoteManager
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.ui.widgets.empty_state import EmptyStateWidget
from deskmind.ui.widgets.task_dialog import TaskDialog
from deskmind.ui.widgets.task_row import TaskRowWidget
from deskmind.utils.datetime_utils import format_datetime, is_overdue, is_today, now_dt


class TodayPage(QWidget):
    """专注展示今日待办、已逾期提醒与今日已完成清单。"""

    def __init__(
        self,
        task_service: TaskService,
        note_manager: StickyNoteManager,
        event_bus: AppEventBus,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_service = task_service
        self.note_manager = note_manager
        self.event_bus = event_bus

        self._build_ui()
        self.event_bus.tasks_changed.connect(self.refresh_today)
        self.refresh_today()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 18)
        root.setSpacing(12)

        # 顶部今日概览进度卡
        summary_card = QFrame(self)
        summary_card.setObjectName("SurfaceCard")
        sum_layout = QHBoxLayout(summary_card)
        sum_layout.setContentsMargins(16, 12, 16, 12)
        sum_layout.setSpacing(16)

        now = datetime.now()
        weekdays = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
        date_col = QVBoxLayout()
        date_col.setSpacing(2)
        date_lbl = QLabel(
            f"{now.strftime('%m 月 %d 日')} · {weekdays[now.weekday()]}",
            summary_card,
        )
        date_lbl.setStyleSheet(f"color: {t.text_primary}; font-size: 15px; font-weight: 700;")
        self.progress_hint = QLabel("今日共 0 项任务", summary_card)
        self.progress_hint.setObjectName("MutedLabel")
        date_col.addWidget(date_lbl)
        date_col.addWidget(self.progress_hint)

        self.progress_bar = QProgressBar(summary_card)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet(
            f"QProgressBar {{ background-color: {t.bg_surface_subtle}; border: none; border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background-color: {t.accent}; border-radius: 4px; }}"
        )

        sum_layout.addLayout(date_col, 1)
        sum_layout.addWidget(self.progress_bar)
        root.addWidget(summary_card)

        # 主列表容器（顶部含默认截止今日的快速添加条）
        main_card = QFrame(self)
        main_card.setObjectName("SurfaceCard")
        main_layout = QVBoxLayout(main_card)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        quick_bar = QFrame(main_card)
        quick_bar.setStyleSheet(
            f"QFrame {{ background-color: {t.bg_surface}; border: none; "
            f"border-bottom: 1px solid {t.border_hairline}; "
            "border-top-left-radius: 10px; border-top-right-radius: 10px; }"
        )
        q_layout = QHBoxLayout(quick_bar)
        q_layout.setContentsMargins(14, 9, 14, 9)
        q_layout.setSpacing(8)

        plus_lbl = QLabel(quick_bar)
        plus_lbl.setPixmap(lucide_pixmap("plus", t.accent, 15))
        self.quick_input = QLineEdit(quick_bar)
        self.quick_input.setPlaceholderText("添加今日待办（默认设定今天 18:00 截止）...")
        self.quick_input.setStyleSheet("border: none; background: transparent; padding: 3px 4px;")
        self.quick_input.returnPressed.connect(self._create_today_task)

        self.quick_priority = QComboBox(quick_bar)
        for p in TaskPriority:
            self.quick_priority.addItem(p.label, p)
        self.quick_priority.setCurrentIndex(1)

        add_btn = QPushButton("添加到今日", quick_bar)
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._create_today_task)

        q_layout.addWidget(plus_lbl)
        q_layout.addWidget(self.quick_input, 1)
        q_layout.addWidget(self.quick_priority)
        q_layout.addWidget(add_btn)
        main_layout.addWidget(quick_bar)

        scroll = QScrollArea(main_card)
        scroll.setWidgetResizable(True)
        self.sections_host = QWidget(scroll)
        self.sections_host.setStyleSheet(f"background-color: {t.bg_surface};")
        self.sections_layout = QVBoxLayout(self.sections_host)
        self.sections_layout.setContentsMargins(0, 0, 0, 10)
        self.sections_layout.setSpacing(0)
        scroll.setWidget(self.sections_host)
        main_layout.addWidget(scroll, 1)

        root.addWidget(main_card, 1)

    def refresh_today(self) -> None:
        """分组渲染已逾期、今日待办与今日已完成任务。"""
        all_tasks = self.task_service.list_tasks()

        overdue_tasks: list[Task] = []
        today_open: list[Task] = []
        today_done: list[Task] = []

        for task in all_tasks:
            is_open = task.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)
            if is_overdue(task.due_at, is_open=is_open):
                overdue_tasks.append(task)
            elif is_today(task.due_at) or is_today(task.created_at):
                if task.status == TaskStatus.COMPLETED:
                    today_done.append(task)
                elif is_open:
                    today_open.append(task)

        total_today = len(today_open) + len(today_done)
        self.progress_bar.setMaximum(max(1, total_today))
        self.progress_bar.setValue(len(today_done) if total_today > 0 else 0)
        self.progress_hint.setText(
            f"今日共 {total_today} 项 · 已完成 {len(today_done)} 项 · 逾期 {len(overdue_tasks)} 项"
        )

        while self.sections_layout.count():
            child = self.sections_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

        if not overdue_tasks and not today_open and not today_done:
            empty = EmptyStateWidget(
                "sun",
                "今日清单已清空",
                "没有逾期或今日待办事项，可在上方输入框快速安排今天的工作。",
                parent=self.sections_host,
            )
            self.sections_layout.addWidget(empty)
            self.sections_layout.addStretch(1)
            return

        if overdue_tasks:
            self._add_section("已逾期", overdue_tasks, LIGHT_TOKENS.danger)
        if today_open:
            self._add_section("今日待办", today_open, LIGHT_TOKENS.accent)
        if today_done:
            self._add_section("今日已完成", today_done, LIGHT_TOKENS.success)

        self.sections_layout.addStretch(1)

    def _add_section(self, title: str, tasks: list[Task], color: str) -> None:
        t = LIGHT_TOKENS
        header = QFrame(self.sections_host)
        header.setStyleSheet(
            f"QFrame {{ background-color: {t.bg_surface_subtle}; border: none; "
            f"border-bottom: 1px solid {t.border_hairline}; }}"
        )
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(14, 7, 14, 7)
        h_layout.setSpacing(8)

        dot = QFrame(header)
        dot.setFixedSize(7, 7)
        dot.setStyleSheet(f"background-color: {color}; border-radius: 3px;")

        lbl = QLabel(title, header)
        lbl.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: 700;")

        cnt = QLabel(str(len(tasks)), header)
        cnt.setStyleSheet(f"color: {t.text_muted}; font-size: 11px; font-weight: 600;")

        h_layout.addWidget(dot)
        h_layout.addWidget(lbl)
        h_layout.addWidget(cnt)
        h_layout.addStretch(1)
        self.sections_layout.addWidget(header)

        for task in tasks:
            row = TaskRowWidget(task, compact=False, show_hover_actions=True, parent=self.sections_host)
            row.toggle_complete_requested.connect(self._toggle_complete)
            row.edit_requested.connect(self._edit_task)
            row.double_clicked.connect(self._edit_task)
            row.note_requested.connect(self.note_manager.open_or_show_for_task)
            row.delete_requested.connect(self._delete_task)
            self.sections_layout.addWidget(row)

    def _create_today_task(self) -> None:
        title = self.quick_input.text().strip()
        if not title:
            return
        due_today = now_dt().replace(hour=18, minute=0, second=0)
        priority = self.quick_priority.currentData() or TaskPriority.NORMAL
        self.task_service.create_task(
            TaskCreate(
                title=title,
                priority=priority,
                due_at=format_datetime(due_today),
            )
        )
        self.quick_input.clear()

    def _toggle_complete(self, task_id: int, completed: bool) -> None:
        self.task_service.update_task(
            task_id,
            TaskUpdate(status=TaskStatus.COMPLETED if completed else TaskStatus.PENDING),
        )

    def _edit_task(self, task_id: int) -> None:
        task = self.task_service.get_task(task_id)
        if task is None:
            return
        dialog = TaskDialog(task=task, parent=self)
        if dialog.exec() == TaskDialog.DialogCode.Accepted:
            self.task_service.update_task(task.id, dialog.to_task_update())

    def _delete_task(self, task_id: int) -> None:
        task = self.task_service.get_task(task_id)
        if task is None:
            return
        reply = QMessageBox.question(
            self,
            "确认删除",
            f"确定要删除任务「{task.title}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.task_service.delete_task(task_id)
