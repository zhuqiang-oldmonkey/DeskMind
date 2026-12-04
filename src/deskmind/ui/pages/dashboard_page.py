"""首页仪表盘页面（Linear + TickTick 风格紧凑工作台）。"""

from datetime import datetime

from loguru import logger
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from deskmind.core.events import AppEventBus
from deskmind.core.workers import run_in_background
from deskmind.models.task import (
    Task,
    TaskActivity,
    TaskCreate,
    TaskPriority,
    TaskStatus,
    TaskUpdate,
)
from deskmind.services.task_service import DashboardData, TaskService
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.note_manager import StickyNoteManager
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.ui.widgets.empty_state import EmptyStateWidget
from deskmind.ui.widgets.task_dialog import TaskDialog
from deskmind.ui.widgets.task_row import TaskRowWidget
from deskmind.ui.widgets.toggle_switch import ToggleSwitch
from deskmind.utils.datetime_utils import format_display_time, is_overdue, is_today, parse_datetime


class _CompactStatCell(QFrame):
    """顶部紧凑统计条中的单个指标格。"""

    clicked = Signal()

    def __init__(
        self,
        label: str,
        icon_name: str,
        accent_color: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        t = LIGHT_TOKENS
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QFrame { background: transparent; border: none; }")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        icon_box = QLabel(self)
        icon_box.setFixedSize(32, 32)
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_box.setStyleSheet(
            f"background-color: {t.bg_surface_subtle}; border-radius: 8px;"
        )
        icon_box.setPixmap(lucide_pixmap(icon_name, accent_color, 16))

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        self.label_lbl = QLabel(label, self)
        self.label_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 11px; font-weight: 500;")
        self.value_lbl = QLabel("0", self)
        self.value_lbl.setStyleSheet(
            f"color: {t.text_primary}; font-size: 20px; font-weight: 700;"
        )
        text_col.addWidget(self.label_lbl)
        text_col.addWidget(self.value_lbl)

        layout.addWidget(icon_box)
        layout.addLayout(text_col, 1)

    def set_value(self, value: int) -> None:
        self.value_lbl.setText(str(value))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class DashboardPage(QWidget):
    """首页工作台：紧凑统计条 + 今日/最近任务列表 + 快捷新建、即将到期与动态。"""

    create_task_requested = Signal()
    open_tasks_requested = Signal()
    open_today_requested = Signal()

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

        self.event_bus.tasks_changed.connect(self.refresh_data)
        self.refresh_data()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(14)

        # 顶部紧凑统计条（单卡四格，消除大卡片空洞）
        stats_strip = QFrame(self)
        stats_strip.setObjectName("SurfaceCard")
        stats_strip.setFixedHeight(66)
        strip_layout = QHBoxLayout(stats_strip)
        strip_layout.setContentsMargins(0, 0, 0, 0)
        strip_layout.setSpacing(0)

        self.stat_today = _CompactStatCell("今日任务", "sun", t.accent, stats_strip)
        self.stat_pending = _CompactStatCell("待完成", "inbox", t.warning, stats_strip)
        self.stat_completed = _CompactStatCell("已完成", "check-square", t.success, stats_strip)
        self.stat_overdue = _CompactStatCell("已逾期", "clock", t.danger, stats_strip)

        self.stat_today.clicked.connect(self.open_today_requested.emit)
        self.stat_pending.clicked.connect(self.open_tasks_requested.emit)
        self.stat_completed.clicked.connect(self.open_tasks_requested.emit)
        self.stat_overdue.clicked.connect(self.open_tasks_requested.emit)

        cells = [self.stat_today, self.stat_pending, self.stat_completed, self.stat_overdue]
        for idx, cell in enumerate(cells):
            strip_layout.addWidget(cell, 1)
            if idx < len(cells) - 1:
                sep = QFrame(stats_strip)
                sep.setFixedWidth(1)
                sep.setStyleSheet(f"background-color: {t.border_hairline}; margin: 12px 0px;")
                strip_layout.addWidget(sep)

        root.addWidget(stats_strip)

        # 中部工作区：左 62%（今日任务 + 最近任务），右 38%（快捷新建 + 即将到期 + 最近动态）
        body = QHBoxLayout()
        body.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        # 今日任务面板
        self.today_card = QFrame(self)
        self.today_card.setObjectName("SurfaceCard")
        today_layout = QVBoxLayout(self.today_card)
        today_layout.setContentsMargins(0, 12, 0, 6)
        today_layout.setSpacing(4)

        today_head = QHBoxLayout()
        today_head.setContentsMargins(14, 0, 12, 6)
        today_title = QLabel("今日任务", self.today_card)
        today_title.setObjectName("SectionTitle")
        self.today_count_badge = QLabel("0", self.today_card)
        self.today_count_badge.setObjectName("BadgeUnconfigured")
        today_more_btn = QPushButton("今日视图", self.today_card)
        today_more_btn.setObjectName("GhostButton")
        today_more_btn.setIcon(lucide_icon("arrow-right", t.text_secondary, 13))
        today_more_btn.setIconSize(QSize(13, 13))
        today_more_btn.clicked.connect(self.open_today_requested.emit)
        today_head.addWidget(today_title)
        today_head.addWidget(self.today_count_badge)
        today_head.addStretch(1)
        today_head.addWidget(today_more_btn)
        today_layout.addLayout(today_head)

        self.today_rows_host = QWidget(self.today_card)
        self.today_rows_layout = QVBoxLayout(self.today_rows_host)
        self.today_rows_layout.setContentsMargins(0, 0, 0, 0)
        self.today_rows_layout.setSpacing(0)
        today_layout.addWidget(self.today_rows_host)
        left_col.addWidget(self.today_card)

        # 最近任务面板
        self.recent_card = QFrame(self)
        self.recent_card.setObjectName("SurfaceCard")
        recent_layout = QVBoxLayout(self.recent_card)
        recent_layout.setContentsMargins(0, 12, 0, 6)
        recent_layout.setSpacing(4)

        recent_head = QHBoxLayout()
        recent_head.setContentsMargins(14, 0, 12, 6)
        recent_title = QLabel("最近任务", self.recent_card)
        recent_title.setObjectName("SectionTitle")
        recent_more_btn = QPushButton("全部任务", self.recent_card)
        recent_more_btn.setObjectName("GhostButton")
        recent_more_btn.setIcon(lucide_icon("arrow-right", t.text_secondary, 13))
        recent_more_btn.setIconSize(QSize(13, 13))
        recent_more_btn.clicked.connect(self.open_tasks_requested.emit)
        recent_head.addWidget(recent_title)
        recent_head.addStretch(1)
        recent_head.addWidget(recent_more_btn)
        recent_layout.addLayout(recent_head)

        recent_scroll = QScrollArea(self.recent_card)
        recent_scroll.setWidgetResizable(True)
        self.recent_rows_host = QWidget(recent_scroll)
        self.recent_rows_layout = QVBoxLayout(self.recent_rows_host)
        self.recent_rows_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_rows_layout.setSpacing(0)
        recent_scroll.setWidget(self.recent_rows_host)
        recent_layout.addWidget(recent_scroll, 1)
        left_col.addWidget(self.recent_card, 1)

        # 右侧辅助栏
        right_col = QVBoxLayout()
        right_col.setSpacing(14)

        # 1. 快捷新建任务卡片
        quick_card = QFrame(self)
        quick_card.setObjectName("SurfaceCard")
        quick_layout = QVBoxLayout(quick_card)
        quick_layout.setContentsMargins(14, 12, 14, 12)
        quick_layout.setSpacing(10)

        quick_title = QLabel("快捷新建任务", quick_card)
        quick_title.setObjectName("SectionTitle")
        quick_layout.addWidget(quick_title)

        self.quick_title_input = QLineEdit(quick_card)
        self.quick_title_input.setPlaceholderText("输入任务标题，回车快速添加...")
        self.quick_title_input.returnPressed.connect(self._create_quick_task)
        quick_layout.addWidget(self.quick_title_input)

        quick_controls = QHBoxLayout()
        quick_controls.setSpacing(8)
        self.quick_priority_combo = QComboBox(quick_card)
        for p in TaskPriority:
            self.quick_priority_combo.addItem(f"{p.label}优先级", p)
        self.quick_priority_combo.setCurrentIndex(1)

        note_lbl = QLabel("贴便签", quick_card)
        note_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        self.quick_note_switch = ToggleSwitch(False, quick_card)

        quick_add_btn = QPushButton("添加", quick_card)
        quick_add_btn.setObjectName("PrimaryButton")
        quick_add_btn.setIcon(lucide_icon("plus", "#FFFFFF", 13))
        quick_add_btn.setIconSize(QSize(13, 13))
        quick_add_btn.clicked.connect(self._create_quick_task)

        quick_controls.addWidget(self.quick_priority_combo, 1)
        quick_controls.addWidget(note_lbl)
        quick_controls.addWidget(self.quick_note_switch)
        quick_controls.addWidget(quick_add_btn)
        quick_layout.addLayout(quick_controls)
        right_col.addWidget(quick_card)

        # 2. 即将到期任务
        upcoming_card = QFrame(self)
        upcoming_card.setObjectName("SurfaceCard")
        upcoming_layout = QVBoxLayout(upcoming_card)
        upcoming_layout.setContentsMargins(14, 12, 14, 10)
        upcoming_layout.setSpacing(8)

        upcoming_title = QLabel("即将到期", upcoming_card)
        upcoming_title.setObjectName("SectionTitle")
        upcoming_layout.addWidget(upcoming_title)

        self.upcoming_host = QWidget(upcoming_card)
        self.upcoming_layout = QVBoxLayout(self.upcoming_host)
        self.upcoming_layout.setContentsMargins(0, 0, 0, 0)
        self.upcoming_layout.setSpacing(6)
        upcoming_layout.addWidget(self.upcoming_host)
        right_col.addWidget(upcoming_card)

        # 3. 最近任务动态
        activity_card = QFrame(self)
        activity_card.setObjectName("SurfaceCard")
        activity_layout = QVBoxLayout(activity_card)
        activity_layout.setContentsMargins(14, 12, 14, 10)
        activity_layout.setSpacing(8)

        activity_title = QLabel("最近任务动态", activity_card)
        activity_title.setObjectName("SectionTitle")
        activity_layout.addWidget(activity_title)

        activity_scroll = QScrollArea(activity_card)
        activity_scroll.setWidgetResizable(True)
        self.activity_host = QWidget(activity_scroll)
        self.activity_layout = QVBoxLayout(self.activity_host)
        self.activity_layout.setContentsMargins(0, 0, 0, 0)
        self.activity_layout.setSpacing(8)
        activity_scroll.setWidget(self.activity_host)
        activity_layout.addWidget(activity_scroll, 1)
        right_col.addWidget(activity_card, 1)

        body.addLayout(left_col, 62)
        body.addLayout(right_col, 38)
        root.addLayout(body, 1)

    def refresh_data(self) -> None:
        """在后台线程汇总仪表盘数据并刷新 UI。"""
        run_in_background(
            fn=self._load_dashboard_bundle,
            on_success=self._apply_bundle,
            on_error=lambda msg: logger.error(f"刷新首页数据失败: {msg}"),
            owner=self,
        )

    def _load_dashboard_bundle(self) -> tuple[DashboardData, list[Task]]:
        dashboard = self.task_service.get_dashboard_data(recent_limit=8, activity_limit=8)
        all_tasks = self.task_service.list_tasks()
        return (dashboard, all_tasks)

    def _apply_bundle(self, payload: tuple[DashboardData, list[Task]]) -> None:
        data, all_tasks = payload
        self.stat_today.set_value(data.stats.today_count)
        self.stat_pending.set_value(data.stats.pending_count)
        self.stat_completed.set_value(data.stats.completed_count)
        self.stat_overdue.set_value(data.stats.overdue_count)

        # 今日任务筛选（今日创建或今日截止）
        today_tasks = [
            task
            for task in all_tasks
            if is_today(task.due_at) or is_today(task.created_at)
        ][:5]
        self.today_count_badge.setText(str(len(today_tasks)))
        self._populate_task_rows(
            self.today_rows_layout,
            today_tasks,
            empty_icon="sun",
            empty_title="今日暂无任务安排",
            empty_sub="可在右侧快捷输入或点击右上角「新建任务」开始规划今日工作。",
            compact=False,
        )

        self._populate_task_rows(
            self.recent_rows_layout,
            data.recent_tasks[:6],
            empty_icon="inbox",
            empty_title="还没有创建任务",
            empty_sub="创建第一条任务，或将其固定为桌面悬浮便签提醒自己。",
            compact=False,
            add_stretch=True,
        )

        # 即将到期（未完结且带截止时间，按时间升序取前 4 条）
        open_with_due = [
            task
            for task in all_tasks
            if task.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS) and task.due_at
        ]
        open_with_due.sort(key=lambda item: parse_datetime(item.due_at) or datetime.max)
        self._populate_upcoming(open_with_due[:4])
        self._populate_activities(data.recent_activities[:4])

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            child = layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()

    def _populate_task_rows(
        self,
        layout: QVBoxLayout,
        tasks: list[Task],
        empty_icon: str,
        empty_title: str,
        empty_sub: str,
        compact: bool = False,
        add_stretch: bool = False,
    ) -> None:
        self._clear_layout(layout)
        if not tasks:
            empty = EmptyStateWidget(
                empty_icon,
                empty_title,
                empty_sub,
                action_text="新建任务",
                parent=self,
            )
            empty.action_clicked.connect(self.create_task_requested.emit)
            layout.addWidget(empty)
            return

        for task in tasks:
            row = TaskRowWidget(task, compact=compact, parent=self)
            row.toggle_complete_requested.connect(self._toggle_task_complete)
            row.edit_requested.connect(self._edit_task_by_id)
            row.note_requested.connect(self._open_note_by_id)
            row.delete_requested.connect(self._delete_task_by_id)
            row.double_clicked.connect(self._edit_task_by_id)
            layout.addWidget(row)

        if add_stretch:
            layout.addStretch(1)

    def _populate_upcoming(self, tasks: list[Task]) -> None:
        t = LIGHT_TOKENS
        self._clear_layout(self.upcoming_layout)
        if not tasks:
            lbl = QLabel("近期暂无设置截止时间的待办任务。", self.upcoming_host)
            lbl.setObjectName("MutedLabel")
            self.upcoming_layout.addWidget(lbl)
            return

        for task in tasks:
            row = QFrame(self.upcoming_host)
            row.setStyleSheet(
                f"QFrame {{ background-color: {t.bg_surface_subtle}; border-radius: 6px; }}"
            )
            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(10, 6, 10, 6)
            r_layout.setSpacing(8)

            overdue = is_overdue(task.due_at, is_open=True)
            dot = QFrame(row)
            dot.setFixedSize(6, 6)
            dot.setStyleSheet(
                f"background-color: {t.danger if overdue else t.accent}; border-radius: 3px;"
            )

            title = QLabel(task.title, row)
            title.setStyleSheet(f"color: {t.text_primary}; font-size: 12px; font-weight: 500;")
            title.setMinimumWidth(80)

            due_lbl = QLabel(format_display_time(task.due_at, "")[5:], row)
            due_lbl.setStyleSheet(
                f"color: {t.danger if overdue else t.text_muted}; font-size: 11px; font-weight: 600;"
            )

            r_layout.addWidget(dot)
            r_layout.addWidget(title, 1)
            r_layout.addWidget(due_lbl)
            self.upcoming_layout.addWidget(row)

    def _populate_activities(self, activities: list[TaskActivity]) -> None:
        t = LIGHT_TOKENS
        self._clear_layout(self.activity_layout)
        if not activities:
            lbl = QLabel("暂无任务动态记录。", self.activity_host)
            lbl.setObjectName("MutedLabel")
            self.activity_layout.addWidget(lbl)
            self.activity_layout.addStretch(1)
            return

        for act in activities:
            item = QWidget(self.activity_host)
            row = QHBoxLayout(item)
            row.setContentsMargins(0, 2, 0, 2)
            row.setSpacing(8)

            icon = QLabel(item)
            icon.setPixmap(lucide_pixmap("activity", t.accent, 13))
            icon.setAlignment(Qt.AlignmentFlag.AlignTop)

            text_col = QVBoxLayout()
            text_col.setSpacing(1)
            detail = f" · {act.detail}" if act.detail else ""
            main_lbl = QLabel(f"{act.action}：{act.task_title}{detail}", item)
            main_lbl.setWordWrap(True)
            main_lbl.setStyleSheet(f"color: {t.text_primary}; font-size: 12px;")
            time_lbl = QLabel(format_display_time(act.created_at, "-"), item)
            time_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
            text_col.addWidget(main_lbl)
            text_col.addWidget(time_lbl)

            row.addWidget(icon)
            row.addLayout(text_col, 1)
            self.activity_layout.addWidget(item)

        self.activity_layout.addStretch(1)

    def _create_quick_task(self) -> None:
        title = self.quick_title_input.text().strip()
        if not title:
            self.quick_title_input.setFocus()
            return
        priority = self.quick_priority_combo.currentData() or TaskPriority.NORMAL
        create_note = self.quick_note_switch.isChecked()
        created = self.task_service.create_task(
            TaskCreate(
                title=title,
                priority=priority,
                create_sticky_note=create_note,
            )
        )
        self.quick_title_input.clear()
        if create_note:
            self.note_manager.open_or_show_for_task(created.id)

    def _toggle_task_complete(self, task_id: int, completed: bool) -> None:
        next_status = TaskStatus.COMPLETED if completed else TaskStatus.PENDING
        self.task_service.update_task(task_id, TaskUpdate(status=next_status))

    def _edit_task_by_id(self, task_id: int) -> None:
        task = self.task_service.get_task(task_id)
        if task is None:
            return
        dialog = TaskDialog(task=task, parent=self)
        if dialog.exec() == TaskDialog.DialogCode.Accepted:
            self.task_service.update_task(task.id, dialog.to_task_update())

    def _open_note_by_id(self, task_id: int) -> None:
        self.note_manager.open_or_show_for_task(task_id)

    def _delete_task_by_id(self, task_id: int) -> None:
        task = self.task_service.get_task(task_id)
        if task is None:
            return
        reply = QMessageBox.question(
            self,
            "确认删除",
            f"确定要删除任务「{task.title}」吗？\n删除后关联桌面便签也会一并移除。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.task_service.delete_task(task_id)
