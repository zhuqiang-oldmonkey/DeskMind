"""新建与编辑任务模态对话框（Linear/Todoist 浅色风格）。"""

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from deskmind.models.task import (
    SOURCE_APP_LABELS,
    Task,
    TaskCreate,
    TaskPriority,
    TaskStatus,
    TaskUpdate,
)
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.ui.widgets.toggle_switch import ToggleSwitch
from deskmind.utils.datetime_utils import DATETIME_FORMAT, parse_datetime


class TaskDialog(QDialog):
    """用于创建或编辑任务的对话框。"""

    def __init__(
        self,
        task: Task | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._editing_task = task
        self.setWindowTitle("编辑任务" if task else "新建任务")
        self.setMinimumWidth(480)
        self.setModal(True)

        self._build_ui()
        if task is not None:
            self._populate_task(task)

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        heading = QLabel("编辑任务信息" if self._editing_task else "新建工作任务", self)
        heading.setStyleSheet(f"color: {t.text_primary}; font-size: 16px; font-weight: 700;")
        layout.addWidget(heading)

        form = QFormLayout()
        form.setSpacing(10)

        self.title_input = QLineEdit(self)
        self.title_input.setPlaceholderText("输入清晰的任务标题（必填）")
        self.title_input.setMaxLength(200)
        form.addRow("任务标题 *", self.title_input)

        self.desc_input = QTextEdit(self)
        self.desc_input.setPlaceholderText("补充任务背景、要求或注意事项（可选）")
        self.desc_input.setFixedHeight(88)
        form.addRow("任务描述", self.desc_input)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(10)

        self.priority_combo = QComboBox(self)
        for p in TaskPriority:
            self.priority_combo.addItem(p.label, p)
        self.priority_combo.setCurrentIndex(1)

        self.status_combo = QComboBox(self)
        for s in TaskStatus:
            self.status_combo.addItem(s.label, s)

        meta_row.addWidget(self.priority_combo, 1)
        meta_row.addWidget(self.status_combo, 1)
        form.addRow("优先级 / 状态", meta_row)

        due_row = QWidget(self)
        due_layout = QHBoxLayout(due_row)
        due_layout.setContentsMargins(0, 0, 0, 0)
        due_layout.setSpacing(10)

        self.due_enabled_check = QCheckBox("启用截止时间", self)
        self.due_edit = QDateTimeEdit(self)
        self.due_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.due_edit.setCalendarPopup(True)
        self.due_edit.setDateTime(QDateTime.currentDateTime().addDays(1))
        self.due_edit.setEnabled(False)
        self.due_enabled_check.toggled.connect(self.due_edit.setEnabled)

        due_layout.addWidget(self.due_enabled_check)
        due_layout.addWidget(self.due_edit, 1)
        form.addRow("截止时间", due_row)

        self.source_combo = QComboBox(self)
        for code, label in SOURCE_APP_LABELS.items():
            self.source_combo.addItem(label, code)
        form.addRow("来源软件", self.source_combo)

        self.assigner_input = QLineEdit(self)
        self.assigner_input.setPlaceholderText("例如：张三（预留字段，可选）")
        self.assigner_input.setMaxLength(100)
        form.addRow("分配人", self.assigner_input)

        layout.addLayout(form)

        # 新建模式下提供同时创建桌面悬浮便签开关
        self.create_note_check: ToggleSwitch | None = None
        if self._editing_task is None:
            note_row = QHBoxLayout()
            note_lbl = QLabel("创建后立即贴到桌面悬浮便签", self)
            note_lbl.setStyleSheet(f"color: {t.text_secondary}; font-weight: 500;")
            self.create_note_check = ToggleSwitch(False, self)
            note_row.addWidget(note_lbl, 1)
            note_row.addWidget(self.create_note_check)
            layout.addLayout(note_row)
        else:
            tip = QLabel("修改保存后将自动同步更新桌面上的关联便签。", self)
            tip.setObjectName("MutedLabel")
            layout.addWidget(tip)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.cancel_btn = QPushButton("取消", self)
        self.cancel_btn.clicked.connect(self.reject)

        self.save_btn = QPushButton(
            "保存修改" if self._editing_task else "创建任务", self
        )
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.clicked.connect(self._on_accept)

        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

    def _populate_task(self, task: Task) -> None:
        self.title_input.setText(task.title)
        self.desc_input.setPlainText(task.description)

        p_idx = self.priority_combo.findData(task.priority)
        if p_idx >= 0:
            self.priority_combo.setCurrentIndex(p_idx)

        s_idx = self.status_combo.findData(task.status)
        if s_idx >= 0:
            self.status_combo.setCurrentIndex(s_idx)

        src_idx = self.source_combo.findData(task.source_app)
        if src_idx >= 0:
            self.source_combo.setCurrentIndex(src_idx)

        self.assigner_input.setText(task.assigner)

        if task.due_at:
            parsed = parse_datetime(task.due_at)
            if parsed is not None:
                self.due_enabled_check.setChecked(True)
                self.due_edit.setDateTime(
                    QDateTime(
                        parsed.year,
                        parsed.month,
                        parsed.day,
                        parsed.hour,
                        parsed.minute,
                        parsed.second,
                    )
                )

    def _on_accept(self) -> None:
        if not self.title_input.text().strip():
            QMessageBox.warning(self, "输入提示", "任务标题不能为空。")
            self.title_input.setFocus()
            return
        self.accept()

    def _selected_due_at(self) -> str | None:
        if not self.due_enabled_check.isChecked():
            return None
        dt = self.due_edit.dateTime().toPython()
        return dt.strftime(DATETIME_FORMAT)

    def to_task_create(self) -> TaskCreate:
        """导出新建任务载荷。"""
        return TaskCreate(
            title=self.title_input.text().strip(),
            description=self.desc_input.toPlainText().strip(),
            source_app=str(self.source_combo.currentData() or "manual"),
            assigner=self.assigner_input.text().strip(),
            due_at=self._selected_due_at(),
            priority=self.priority_combo.currentData(),
            status=self.status_combo.currentData(),
            create_sticky_note=(
                bool(self.create_note_check.isChecked())
                if self.create_note_check is not None
                else False
            ),
        )

    def to_task_update(self) -> TaskUpdate:
        """导出更新任务载荷。"""
        due_at = self._selected_due_at()
        return TaskUpdate(
            title=self.title_input.text().strip(),
            description=self.desc_input.toPlainText().strip(),
            source_app=str(self.source_combo.currentData() or "manual"),
            assigner=self.assigner_input.text().strip(),
            due_at=due_at,
            clear_due_at=(due_at is None),
            priority=self.priority_combo.currentData(),
            status=self.status_combo.currentData(),
        )
