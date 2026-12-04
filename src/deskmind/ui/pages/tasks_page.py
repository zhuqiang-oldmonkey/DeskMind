"""我的任务页面（参考 Todoist + Linear 的紧凑列表与右侧任务检视器）。"""

from datetime import datetime

from loguru import logger
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from deskmind.core.events import AppEventBus
from deskmind.models.task import (
    Task,
    TaskCreate,
    TaskFilter,
    TaskPriority,
    TaskStatus,
    TaskUpdate,
)
from deskmind.services.task_service import TaskService
from deskmind.ui.icons import lucide_icon
from deskmind.ui.note_manager import StickyNoteManager
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.ui.widgets.empty_state import EmptyStateWidget
from deskmind.ui.widgets.task_dialog import TaskDialog
from deskmind.ui.widgets.task_row import TaskRowWidget
from deskmind.utils.datetime_utils import format_display_time, parse_datetime


class TasksPage(QWidget):
    """任务中心页面：分段筛选、排序、内联快速新增、单行悬停列表与右侧详情检视。"""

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
        self._tasks: list[Task] = []
        self._row_widgets: dict[int, TaskRowWidget] = {}
        self._selected_task_id: int | None = None
        self._active_status: TaskStatus | None = None
        self._updating_detail = False

        self._build_ui()
        self.event_bus.tasks_changed.connect(self.refresh_tasks)
        self.refresh_tasks()

    def visible_task_count(self) -> int:
        """返回当前筛选后展示的任务行数。"""
        return len(self._tasks)

    def set_search_keyword(self, keyword: str) -> None:
        """由顶部全局搜索框同步筛选关键字。"""
        if self.search_input.text() != keyword:
            self.search_input.setText(keyword)

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 18)
        root.setSpacing(12)

        # 顶部筛选条：状态分段胶囊 + 优先级 + 排序 + 搜索
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(10)

        seg_frame = QFrame(self)
        seg_frame.setStyleSheet(
            f"QFrame {{ background-color: {t.bg_surface_subtle}; "
            f"border: 1px solid {t.border_hairline}; border-radius: 7px; }}"
        )
        seg_layout = QHBoxLayout(seg_frame)
        seg_layout.setContentsMargins(3, 3, 3, 3)
        seg_layout.setSpacing(2)

        self._status_group = QButtonGroup(self)
        self._status_group.setExclusive(True)
        status_tabs: list[tuple[str, TaskStatus | None]] = [
            ("全部", None),
            ("待处理", TaskStatus.PENDING),
            ("进行中", TaskStatus.IN_PROGRESS),
            ("已完成", TaskStatus.COMPLETED),
            ("已取消", TaskStatus.CANCELLED),
        ]
        for idx, (label, status_val) in enumerate(status_tabs):
            btn = QPushButton(label, seg_frame)
            btn.setObjectName("SegmentButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if idx == 0:
                btn.setChecked(True)
            btn.clicked.connect(
                lambda _checked=False, s=status_val: self._set_status_filter(s)
            )
            self._status_group.addButton(btn)
            seg_layout.addWidget(btn)

        self.priority_filter = QComboBox(self)
        self.priority_filter.addItem("全部优先级", None)
        for p in TaskPriority:
            self.priority_filter.addItem(f"{p.label}优先级", p)
        self.priority_filter.currentIndexChanged.connect(self.refresh_tasks)

        self.sort_combo = QComboBox(self)
        self.sort_combo.addItem("默认排序", "default")
        self.sort_combo.addItem("按截止时间", "due_at")
        self.sort_combo.addItem("按优先级", "priority")
        self.sort_combo.addItem("按创建时间", "created_at")
        self.sort_combo.currentIndexChanged.connect(self.refresh_tasks)

        self.search_input = QLineEdit(self)
        self.search_input.setObjectName("SearchInput")
        self.search_input.setPlaceholderText("筛选标题、描述或分配人...")
        self.search_input.textChanged.connect(self.refresh_tasks)

        filter_bar.addWidget(seg_frame)
        filter_bar.addWidget(self.priority_filter)
        filter_bar.addWidget(self.sort_combo)
        filter_bar.addWidget(self.search_input, 1)
        root.addLayout(filter_bar)

        # 主体分割：左紧凑任务列表 + 右详情检视器
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setHandleWidth(1)

        list_card = QFrame(splitter)
        list_card.setObjectName("SurfaceCard")
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(0)

        # 内联快速新增栏（Todoist 交互）
        quick_bar = QFrame(list_card)
        quick_bar.setStyleSheet(
            f"QFrame {{ background-color: {t.bg_surface}; border: none; "
            f"border-bottom: 1px solid {t.border_hairline}; "
            "border-top-left-radius: 10px; border-top-right-radius: 10px; }"
        )
        quick_layout = QHBoxLayout(quick_bar)
        quick_layout.setContentsMargins(12, 8, 12, 8)
        quick_layout.setSpacing(8)

        plus_icon = QLabel(quick_bar)
        plus_icon.setPixmap(lucide_pixmap_safe("plus", t.accent, 15))
        self.inline_input = QLineEdit(quick_bar)
        self.inline_input.setPlaceholderText("快速添加任务：输入标题后按回车创建...")
        self.inline_input.setStyleSheet("border: none; background: transparent; padding: 3px 4px;")
        self.inline_input.returnPressed.connect(self._inline_create_task)

        self.inline_priority = QComboBox(quick_bar)
        for p in TaskPriority:
            self.inline_priority.addItem(p.label, p)
        self.inline_priority.setCurrentIndex(1)

        inline_btn = QPushButton("添加", quick_bar)
        inline_btn.setObjectName("PrimaryButton")
        inline_btn.clicked.connect(self._inline_create_task)

        quick_layout.addWidget(plus_icon)
        quick_layout.addWidget(self.inline_input, 1)
        quick_layout.addWidget(self.inline_priority)
        quick_layout.addWidget(inline_btn)
        list_layout.addWidget(quick_bar)

        # 列表滚动区
        self.scroll = QScrollArea(list_card)
        self.scroll.setWidgetResizable(True)
        self.rows_host = QWidget(self.scroll)
        self.rows_host.setStyleSheet(f"background-color: {t.bg_surface};")
        self.rows_layout = QVBoxLayout(self.rows_host)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        self.scroll.setWidget(self.rows_host)
        list_layout.addWidget(self.scroll, 1)

        # 右侧任务详情面板
        self.detail_panel = QFrame(splitter)
        self.detail_panel.setObjectName("SurfaceCard")
        self.detail_panel.setMinimumWidth(310)
        self.detail_panel.setMaximumWidth(370)
        detail_layout = QVBoxLayout(self.detail_panel)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(12)

        detail_top = QHBoxLayout()
        self.d_id = QLabel("任务详情", self.detail_panel)
        self.d_id.setStyleSheet(
            f"color: {t.text_muted}; font-size: 12px; font-weight: 600;"
        )

        self.complete_btn = QPushButton("完成", self.detail_panel)
        self.complete_btn.setObjectName("SuccessButton")
        self.complete_btn.setIcon(lucide_icon("check", t.success, 13))
        self.complete_btn.setIconSize(QSize(13, 13))
        self.complete_btn.clicked.connect(self.complete_selected_task)

        self.note_btn = QPushButton(self.detail_panel)
        self.note_btn.setObjectName("GhostButton")
        self.note_btn.setToolTip("创建/显示桌面悬浮便签")
        self.note_btn.setIcon(lucide_icon("sticky-note", t.accent, 15))
        self.note_btn.setIconSize(QSize(15, 15))
        self.note_btn.clicked.connect(self.open_note_for_selected_task)

        self.edit_btn = QPushButton(self.detail_panel)
        self.edit_btn.setObjectName("GhostButton")
        self.edit_btn.setToolTip("编辑完整信息")
        self.edit_btn.setIcon(lucide_icon("edit-3", t.text_secondary, 15))
        self.edit_btn.setIconSize(QSize(15, 15))
        self.edit_btn.clicked.connect(self.edit_selected_task)

        self.delete_btn = QPushButton(self.detail_panel)
        self.delete_btn.setObjectName("GhostButton")
        self.delete_btn.setToolTip("删除任务")
        self.delete_btn.setIcon(lucide_icon("trash-2", t.danger, 15))
        self.delete_btn.setIconSize(QSize(15, 15))
        self.delete_btn.clicked.connect(self.delete_selected_task)

        detail_top.addWidget(self.d_id)
        detail_top.addStretch(1)
        detail_top.addWidget(self.complete_btn)
        detail_top.addWidget(self.note_btn)
        detail_top.addWidget(self.edit_btn)
        detail_top.addWidget(self.delete_btn)
        detail_layout.addLayout(detail_top)

        self.detail_empty = EmptyStateWidget(
            "check-square",
            "未选择任务",
            "点击左侧任意一条任务查看完整详情并快速修改属性。",
            parent=self.detail_panel,
        )
        detail_layout.addWidget(self.detail_empty)

        self.detail_body = QWidget(self.detail_panel)
        body_layout = QVBoxLayout(self.detail_body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(12)

        self.d_title = QLabel("-", self.detail_body)
        self.d_title.setWordWrap(True)
        self.d_title.setStyleSheet(
            f"color: {t.text_primary}; font-size: 15px; font-weight: 700;"
        )
        body_layout.addWidget(self.d_title)

        self.d_desc = QTextEdit(self.detail_body)
        self.d_desc.setReadOnly(True)
        self.d_desc.setFixedHeight(84)
        self.d_desc.setStyleSheet(
            f"background-color: {t.bg_surface_subtle}; border: 1px solid {t.border_hairline}; "
            f"border-radius: 7px; color: {t.text_secondary}; font-size: 12px;"
        )
        body_layout.addWidget(self.d_desc)

        sep = QFrame(self.detail_body)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {t.border_hairline};")
        body_layout.addWidget(sep)

        form = QFormLayout()
        form.setSpacing(9)

        self.d_priority_combo = QComboBox(self.detail_body)
        for p in TaskPriority:
            self.d_priority_combo.addItem(p.label, p)
        self.d_priority_combo.currentIndexChanged.connect(self._on_quick_priority_changed)

        self.d_status_combo = QComboBox(self.detail_body)
        for s in TaskStatus:
            self.d_status_combo.addItem(s.label, s)
        self.d_status_combo.currentIndexChanged.connect(self._on_quick_status_changed)

        self.d_source = QLabel("-", self.detail_body)
        self.d_assigner = QLabel("-", self.detail_body)
        self.d_due = QLabel("-", self.detail_body)
        self.d_created = QLabel("-", self.detail_body)
        self.d_updated = QLabel("-", self.detail_body)

        for lbl in (self.d_source, self.d_assigner, self.d_due, self.d_created, self.d_updated):
            lbl.setStyleSheet(f"color: {t.text_primary}; font-size: 12px;")

        form.addRow("优先级", self.d_priority_combo)
        form.addRow("状态", self.d_status_combo)
        form.addRow("来源软件", self.d_source)
        form.addRow("分配人", self.d_assigner)
        form.addRow("截止时间", self.d_due)
        form.addRow("创建时间", self.d_created)
        form.addRow("更新时间", self.d_updated)
        body_layout.addLayout(form)

        # 底部显式动作按钮
        full_note_btn = QPushButton("弹出 / 显示桌面悬浮便签", self.detail_body)
        full_note_btn.setObjectName("PrimaryButton")
        full_note_btn.setIcon(lucide_icon("sticky-note", "#FFFFFF", 14))
        full_note_btn.setIconSize(QSize(14, 14))
        full_note_btn.clicked.connect(self.open_note_for_selected_task)
        body_layout.addStretch(1)
        body_layout.addWidget(full_note_btn)

        detail_layout.addWidget(self.detail_body, 1)

        splitter.addWidget(list_card)
        splitter.addWidget(self.detail_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

        self._show_detail(None)

    def _set_status_filter(self, status: TaskStatus | None) -> None:
        self._active_status = status
        self.refresh_tasks()

    def refresh_tasks(self) -> None:
        """按当前筛选与排序条件重新加载任务列表。"""
        task_filter = TaskFilter(
            status=self._active_status,
            priority=self.priority_filter.currentData(),
            keyword=self.search_input.text().strip(),
        )
        tasks = self.task_service.list_tasks(task_filter)
        self._tasks = self._apply_sort(tasks)

        while self.rows_layout.count():
            child = self.rows_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()
        self._row_widgets.clear()

        if not self._tasks:
            empty = EmptyStateWidget(
                "inbox",
                "没有匹配的任务",
                "尝试调整筛选条件，或使用上方快速输入框创建一条新任务。",
                action_text="新建任务",
                parent=self.rows_host,
            )
            empty.action_clicked.connect(self.open_create_dialog)
            self.rows_layout.addWidget(empty)
            self.rows_layout.addStretch(1)
            self._selected_task_id = None
            self._show_detail(None)
            return

        selected_task: Task | None = None
        for task in self._tasks:
            row = TaskRowWidget(task, compact=False, show_hover_actions=True, parent=self.rows_host)
            row.clicked.connect(self._select_task)
            row.double_clicked.connect(lambda _tid: self.edit_selected_task())
            row.toggle_complete_requested.connect(self._on_row_toggle_complete)
            row.edit_requested.connect(self._edit_task_by_id)
            row.note_requested.connect(self.note_manager.open_or_show_for_task)
            row.delete_requested.connect(self._delete_task_by_id)
            self.rows_layout.addWidget(row)
            self._row_widgets[task.id] = row
            if task.id == self._selected_task_id:
                selected_task = task

        self.rows_layout.addStretch(1)

        if selected_task is None:
            selected_task = self._tasks[0]
            self._selected_task_id = selected_task.id

        self._highlight_selected(selected_task.id)
        self._show_detail(selected_task)

    def _apply_sort(self, tasks: list[Task]) -> list[Task]:
        mode = self.sort_combo.currentData()
        if mode == "due_at":
            return sorted(
                tasks,
                key=lambda item: (
                    item.due_at is None,
                    parse_datetime(item.due_at) or datetime.max,
                ),
            )
        if mode == "priority":
            order = {
                TaskPriority.URGENT: 0,
                TaskPriority.HIGH: 1,
                TaskPriority.NORMAL: 2,
                TaskPriority.LOW: 3,
            }
            return sorted(tasks, key=lambda item: (order[item.priority], -item.id))
        if mode == "created_at":
            return sorted(tasks, key=lambda item: (item.created_at, item.id), reverse=True)
        return tasks

    def _select_task(self, task_id: int) -> None:
        self._selected_task_id = task_id
        self._highlight_selected(task_id)
        task = self._current_selected_task()
        self._show_detail(task)

    def _highlight_selected(self, task_id: int) -> None:
        for tid, row in self._row_widgets.items():
            row.set_selected(tid == task_id)

    def _current_selected_task(self) -> Task | None:
        if self._selected_task_id is None:
            return None
        for task in self._tasks:
            if task.id == self._selected_task_id:
                return task
        return self.task_service.get_task(self._selected_task_id)

    def _show_detail(self, task: Task | None) -> None:
        has_task = task is not None
        self.detail_empty.setVisible(not has_task)
        self.detail_body.setVisible(has_task)
        for btn in (self.complete_btn, self.note_btn, self.edit_btn, self.delete_btn):
            btn.setEnabled(has_task)

        if task is None:
            self.d_id.setText("任务详情")
            return

        self._updating_detail = True
        try:
            self.d_id.setText(f"TASK-{task.id}")
            self.d_title.setText(task.title)
            self.d_desc.setPlainText(task.description or "暂无任务描述")
            self.d_source.setText(task.source_label)
            self.d_assigner.setText(task.assigner or "未指定")
            self.d_due.setText(format_display_time(task.due_at, fallback="未设置"))
            self.d_created.setText(format_display_time(task.created_at, fallback="-"))
            self.d_updated.setText(format_display_time(task.updated_at, fallback="-"))

            p_idx = self.d_priority_combo.findData(task.priority)
            if p_idx >= 0:
                self.d_priority_combo.setCurrentIndex(p_idx)
            s_idx = self.d_status_combo.findData(task.status)
            if s_idx >= 0:
                self.d_status_combo.setCurrentIndex(s_idx)

            is_done = task.status == TaskStatus.COMPLETED
            self.complete_btn.setEnabled(not is_done)
            self.complete_btn.setText("已完成" if is_done else "完成")
        finally:
            self._updating_detail = False

    def _inline_create_task(self) -> None:
        title = self.inline_input.text().strip()
        if not title:
            return
        priority = self.inline_priority.currentData() or TaskPriority.NORMAL
        created = self.task_service.create_task(TaskCreate(title=title, priority=priority))
        self._selected_task_id = created.id
        self.inline_input.clear()

    def open_create_dialog(self) -> None:
        """弹出新建任务对话框；若勾选同时贴便签则立刻打开悬浮窗。"""
        dialog = TaskDialog(parent=self)
        if dialog.exec() != TaskDialog.DialogCode.Accepted:
            return
        try:
            payload = dialog.to_task_create()
            created = self.task_service.create_task(payload)
            self._selected_task_id = created.id
            if payload.create_sticky_note:
                self.note_manager.open_or_show_for_task(created.id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("创建任务失败")
            QMessageBox.critical(self, "创建失败", f"保存任务时出错：{exc}")

    def edit_selected_task(self) -> None:
        if self._selected_task_id is not None:
            self._edit_task_by_id(self._selected_task_id)

    def _edit_task_by_id(self, task_id: int) -> None:
        task = self.task_service.get_task(task_id)
        if task is None:
            return
        dialog = TaskDialog(task=task, parent=self)
        if dialog.exec() != TaskDialog.DialogCode.Accepted:
            return
        try:
            self.task_service.update_task(task.id, dialog.to_task_update())
        except Exception as exc:  # noqa: BLE001
            logger.exception("编辑任务失败")
            QMessageBox.critical(self, "更新失败", f"更新任务时出错：{exc}")

    def complete_selected_task(self) -> None:
        if self._selected_task_id is None:
            return
        self.task_service.complete_task(self._selected_task_id)

    def _on_row_toggle_complete(self, task_id: int, completed: bool) -> None:
        self._selected_task_id = task_id
        next_status = TaskStatus.COMPLETED if completed else TaskStatus.PENDING
        self.task_service.update_task(task_id, TaskUpdate(status=next_status))

    def delete_selected_task(self) -> None:
        if self._selected_task_id is not None:
            self._delete_task_by_id(self._selected_task_id)

    def _delete_task_by_id(self, task_id: int) -> None:
        task = self.task_service.get_task(task_id)
        if task is None:
            return
        reply = QMessageBox.question(
            self,
            "确认删除",
            f"确定要删除任务「{task.title}」吗？\n删除后关联的桌面便签也会一并移除。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.task_service.delete_task(task_id)

    def open_note_for_selected_task(self) -> None:
        if self._selected_task_id is not None:
            self.note_manager.open_or_show_for_task(self._selected_task_id)

    def _on_quick_priority_changed(self) -> None:
        if self._updating_detail:
            return
        task = self._current_selected_task()
        if task is None:
            return
        priority = self.d_priority_combo.currentData()
        if priority is not None and priority != task.priority:
            self.task_service.change_priority(task.id, priority)

    def _on_quick_status_changed(self) -> None:
        if self._updating_detail:
            return
        task = self._current_selected_task()
        if task is None:
            return
        status = self.d_status_combo.currentData()
        if status is not None and status != task.status:
            self.task_service.update_task(task.id, TaskUpdate(status=status))


def lucide_pixmap_safe(name: str, color: str, size: int):
    from deskmind.ui.icons import lucide_pixmap

    return lucide_pixmap(name, color, size)
