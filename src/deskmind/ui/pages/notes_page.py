"""便签管理页面：两列紧凑便签卡片网格 + 坐标设置 + 快捷显隐管理。"""

from loguru import logger
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from deskmind.core.events import AppEventBus
from deskmind.models.note import StickyNoteWithTask
from deskmind.models.task import TaskPriority
from deskmind.services.note_service import NoteService
from deskmind.services.task_service import TaskService
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.note_manager import StickyNoteManager
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.ui.widgets.empty_state import EmptyStateWidget
from deskmind.ui.widgets.task_dialog import TaskDialog
from deskmind.utils.datetime_utils import format_display_time


def _priority_color(priority: TaskPriority) -> str:
    t = LIGHT_TOKENS
    return {
        TaskPriority.URGENT: t.priority_urgent,
        TaskPriority.HIGH: t.priority_high,
        TaskPriority.NORMAL: t.priority_normal,
        TaskPriority.LOW: t.priority_low,
    }[priority]


class NotePositionDialog(QDialog):
    """设置单个桌面便签屏幕显示位置的对话框。"""

    def __init__(
        self,
        item: StickyNoteWithTask,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"设置便签位置 - {item.task.title}")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self.preset_combo = QComboBox(self)
        self.preset_combo.addItem("自定义坐标", "custom")
        self.preset_combo.addItem("屏幕右上角", "top_right")
        self.preset_combo.addItem("屏幕左上角", "top_left")
        self.preset_combo.addItem("屏幕右下角", "bottom_right")
        self.preset_combo.addItem("屏幕左下角", "bottom_left")
        self.preset_combo.addItem("屏幕居中", "center")
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)

        self.x_spin = QSpinBox(self)
        self.x_spin.setRange(-2000, 10000)
        self.x_spin.setValue(item.note.pos_x)

        self.y_spin = QSpinBox(self)
        self.y_spin.setRange(-2000, 10000)
        self.y_spin.setValue(item.note.pos_y)

        form.addRow("快速预设", self.preset_combo)
        form.addRow("X 坐标 (px)", self.x_spin)
        form.addRow("Y 坐标 (px)", self.y_spin)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("应用位置", self)
        ok_btn.setObjectName("PrimaryButton")
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)
        layout.addLayout(btn_row)

    def _apply_preset(self) -> None:
        key = self.preset_combo.currentData()
        if key == "custom":
            return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        note_w, note_h = 300, 190
        mapping = {
            "top_right": (avail.right() - note_w - 24, avail.top() + 32),
            "top_left": (avail.left() + 24, avail.top() + 32),
            "bottom_right": (avail.right() - note_w - 24, avail.bottom() - note_h - 24),
            "bottom_left": (avail.left() + 24, avail.bottom() - note_h - 24),
            "center": (
                avail.left() + (avail.width() - note_w) // 2,
                avail.top() + (avail.height() - note_h) // 2,
            ),
        }
        if key in mapping:
            x, y = mapping[key]
            self.x_spin.setValue(x)
            self.y_spin.setValue(y)

    def coords(self) -> tuple[int, int]:
        return (self.x_spin.value(), self.y_spin.value())


class PickTaskForNoteDialog(QDialog):
    """选择已有任务以创建桌面悬浮便签。"""

    def __init__(self, task_service: TaskService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择任务创建桌面便签")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        label = QLabel("请选择要贴到桌面的任务：", self)
        self.task_combo = QComboBox(self)
        for task in task_service.list_tasks():
            self.task_combo.addItem(
                f"#{task.id} [{task.priority.label}] {task.title} ({task.status.label})",
                task.id,
            )

        layout.addWidget(label)
        layout.addWidget(self.task_combo)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("创建/显示便签", self)
        ok_btn.setObjectName("PrimaryButton")
        ok_btn.setEnabled(self.task_combo.count() > 0)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)
        layout.addLayout(btn_row)

    def selected_task_id(self) -> int | None:
        data = self.task_combo.currentData()
        return int(data) if data is not None else None


class NotesPage(QWidget):
    """便签管理页面：紧凑卡片网格布局。"""

    def __init__(
        self,
        note_service: NoteService,
        task_service: TaskService,
        note_manager: StickyNoteManager,
        event_bus: AppEventBus,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.note_service = note_service
        self.task_service = task_service
        self.note_manager = note_manager
        self.event_bus = event_bus

        self._build_ui()
        self.event_bus.notes_changed.connect(self.refresh_notes)
        self.event_bus.tasks_changed.connect(self.refresh_notes)
        self.refresh_notes()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 18)
        root.setSpacing(12)

        # 顶部控制栏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.summary_label = QLabel("共 0 张便签", self)
        self.summary_label.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px; font-weight: 500;")

        self.show_all_btn = QPushButton("全部显示", self)
        self.show_all_btn.setIcon(lucide_icon("eye", t.text_secondary, 14))
        self.show_all_btn.setIconSize(QSize(14, 14))
        self.show_all_btn.clicked.connect(self.note_manager.show_all_notes)

        self.hide_all_btn = QPushButton("全部隐藏", self)
        self.hide_all_btn.setIcon(lucide_icon("eye-off", t.text_secondary, 14))
        self.hide_all_btn.setIconSize(QSize(14, 14))
        self.hide_all_btn.clicked.connect(self.note_manager.hide_all_notes)

        self.create_btn = QPushButton("为任务创建便签", self)
        self.create_btn.setObjectName("PrimaryButton")
        self.create_btn.setIcon(lucide_icon("plus", "#FFFFFF", 14))
        self.create_btn.setIconSize(QSize(14, 14))
        self.create_btn.clicked.connect(self._create_note_for_task)

        toolbar.addWidget(self.summary_label)
        toolbar.addStretch(1)
        toolbar.addWidget(self.show_all_btn)
        toolbar.addWidget(self.hide_all_btn)
        toolbar.addWidget(self.create_btn)
        root.addLayout(toolbar)

        # 卡片滚动网格
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.grid_host = QWidget(self.scroll)
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(0, 0, 4, 8)
        self.grid_layout.setSpacing(12)
        self.grid_layout.setColumnStretch(0, 1)
        self.grid_layout.setColumnStretch(1, 1)
        self.scroll.setWidget(self.grid_host)
        root.addWidget(self.scroll, 1)

    def refresh_notes(self) -> None:
        """刷新便签卡片网格。"""
        items = self.note_service.list_notes_with_tasks()
        visible_count = sum(1 for item in items if item.note.is_visible)
        self.summary_label.setText(
            f"共 {len(items)} 张便签 · {visible_count} 张桌面显示中（关闭便签不会删除任务）"
        )

        while self.grid_layout.count():
            child = self.grid_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

        if not items:
            empty = EmptyStateWidget(
                "sticky-note",
                "还没有桌面悬浮便签",
                "你可以从任务中创建便签，将重点工作固定在桌面上提醒自己。",
                action_text="为任务创建便签",
                parent=self.grid_host,
            )
            empty.action_clicked.connect(self._create_note_for_task)
            self.grid_layout.addWidget(empty, 0, 0, 1, 2)
            return

        for idx, item in enumerate(items):
            card = self._build_note_card(item)
            row = idx // 2
            col = idx % 2
            self.grid_layout.addWidget(card, row, col)

        spacer_row = (len(items) + 1) // 2
        self.grid_layout.setRowStretch(spacer_row, 1)

    def _build_note_card(self, item: StickyNoteWithTask) -> QFrame:
        t = LIGHT_TOKENS
        note = item.note
        task = item.task
        p_color = _priority_color(task.priority)

        card = QFrame(self.grid_host)
        card.setObjectName("SurfaceCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 10)
        card_layout.setSpacing(8)

        # 顶部 3px 优先级细条（内缩圆角，避免越出卡片圆角）
        strip = QFrame(card)
        strip.setFixedHeight(3)
        strip.setStyleSheet(
            f"background-color: {p_color}; border-radius: 1px; margin: 6px 14px 0px 14px;"
        )
        card_layout.addWidget(strip)

        # 头部标签行
        head = QHBoxLayout()
        head.setContentsMargins(14, 2, 14, 0)
        head.setSpacing(8)

        vis_badge = QLabel("显示中" if note.is_visible else "已隐藏", card)
        vis_badge.setObjectName("BadgeActive" if note.is_visible else "BadgeUnconfigured")

        pin_badge = QLabel("置顶" if note.always_on_top else "未置顶", card)
        pin_badge.setStyleSheet(
            f"background-color: {t.accent_soft if note.always_on_top else t.bg_surface_subtle}; "
            f"color: {t.accent_text if note.always_on_top else t.text_muted}; "
            "border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 500;"
        )

        p_lbl = QLabel(f"{task.priority.label}优先级", card)
        p_lbl.setStyleSheet(f"color: {p_color}; font-size: 11px; font-weight: 600;")

        head.addWidget(vis_badge)
        head.addWidget(pin_badge)
        head.addStretch(1)
        head.addWidget(p_lbl)
        card_layout.addLayout(head)

        # 任务标题与内容预览
        body = QVBoxLayout()
        body.setContentsMargins(14, 0, 14, 0)
        body.setSpacing(4)
        title_lbl = QLabel(task.title, card)
        title_lbl.setWordWrap(True)
        title_lbl.setStyleSheet(f"color: {t.text_primary}; font-size: 14px; font-weight: 600;")
        body.addWidget(title_lbl)

        desc = task.description.strip() or "暂无任务描述"
        desc_lbl = QLabel(desc if len(desc) <= 72 else f"{desc[:69]}...", card)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        body.addWidget(desc_lbl)
        card_layout.addLayout(body)

        # 元数据行：来源、截止时间、位置
        meta = QHBoxLayout()
        meta.setContentsMargins(14, 2, 14, 0)
        meta.setSpacing(12)

        src_lbl = QLabel(f"来源：{task.source_label}", card)
        src_lbl.setObjectName("MutedLabel")
        due_lbl = QLabel(f"截止：{format_display_time(task.due_at, '未设置')}", card)
        due_lbl.setObjectName("MutedLabel")
        pos_lbl = QLabel(f"坐标：({note.pos_x}, {note.pos_y})", card)
        pos_lbl.setObjectName("MutedLabel")

        meta.addWidget(src_lbl)
        meta.addWidget(due_lbl)
        meta.addStretch(1)
        meta.addWidget(pos_lbl)
        card_layout.addLayout(meta)
        card_layout.addStretch(1)

        # 细分割线与操作按钮栏
        sep = QFrame(card)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {t.border_hairline}; margin: 0 14px;")
        card_layout.addWidget(sep)

        actions = QHBoxLayout()
        actions.setContentsMargins(12, 0, 12, 0)
        actions.setSpacing(6)

        toggle_vis_btn = QPushButton("隐藏" if note.is_visible else "显示", card)
        toggle_vis_btn.setIcon(
            lucide_icon("eye-off" if note.is_visible else "eye", t.text_secondary, 13)
        )
        toggle_vis_btn.setIconSize(QSize(13, 13))
        toggle_vis_btn.clicked.connect(
            lambda _checked=False, nid=note.id, target=not note.is_visible: (
                self.note_service.set_visibility(nid, target)
            )
        )

        pos_btn = QPushButton("位置", card)
        pos_btn.setIcon(lucide_icon("move", t.text_secondary, 13))
        pos_btn.setIconSize(QSize(13, 13))
        pos_btn.clicked.connect(
            lambda _checked=False, current=item: self._edit_position(current)
        )

        pin_btn = QPushButton("取消置顶" if note.always_on_top else "置顶", card)
        pin_btn.setIcon(
            lucide_icon("pin-off" if note.always_on_top else "pin", t.text_secondary, 13)
        )
        pin_btn.setIconSize(QSize(13, 13))
        pin_btn.clicked.connect(
            lambda _checked=False, nid=note.id, target=not note.always_on_top: (
                self.note_service.update_always_on_top(nid, target)
            )
        )

        edit_btn = QPushButton(card)
        edit_btn.setObjectName("GhostButton")
        edit_btn.setToolTip("编辑关联任务")
        edit_btn.setIcon(lucide_icon("edit-3", t.text_secondary, 14))
        edit_btn.setIconSize(QSize(14, 14))
        edit_btn.clicked.connect(
            lambda _checked=False, tid=task.id: self._edit_task(tid)
        )

        remove_btn = QPushButton(card)
        remove_btn.setObjectName("GhostButton")
        remove_btn.setToolTip("移除便签（保留任务）")
        remove_btn.setIcon(lucide_icon("trash-2", t.danger, 14))
        remove_btn.setIconSize(QSize(14, 14))
        remove_btn.clicked.connect(
            lambda _checked=False, nid=note.id, title=task.title: (
                self._delete_note(nid, title)
            )
        )

        actions.addWidget(toggle_vis_btn)
        actions.addWidget(pos_btn)
        actions.addWidget(pin_btn)
        actions.addStretch(1)
        actions.addWidget(edit_btn)
        actions.addWidget(remove_btn)
        card_layout.addLayout(actions)

        return card

    def _create_note_for_task(self) -> None:
        tasks = self.task_service.list_tasks()
        if not tasks:
            QMessageBox.information(
                self, "提示", "当前还没有任务，请先在「我的任务」创建一个任务。"
            )
            return
        dialog = PickTaskForNoteDialog(self.task_service, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        task_id = dialog.selected_task_id()
        if task_id is None:
            return
        try:
            self.note_manager.open_or_show_for_task(task_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("创建桌面便签失败")
            QMessageBox.critical(self, "创建失败", f"无法创建桌面便签：{exc}")

    def _edit_position(self, item: StickyNoteWithTask) -> None:
        dialog = NotePositionDialog(item, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        x, y = dialog.coords()
        self.note_service.update_position(item.note.id, x, y)

    def _edit_task(self, task_id: int) -> None:
        task = self.task_service.get_task(task_id)
        if task is None:
            return
        dialog = TaskDialog(task=task, parent=self)
        if dialog.exec() == TaskDialog.DialogCode.Accepted:
            self.task_service.update_task(task.id, dialog.to_task_update())

    def _delete_note(self, note_id: int, title: str) -> None:
        reply = QMessageBox.question(
            self,
            "移除便签",
            f"确定移除「{title}」的桌面便签记录吗？\n（关联任务仍会完整保留在任务列表中）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.note_service.delete_note(note_id)
