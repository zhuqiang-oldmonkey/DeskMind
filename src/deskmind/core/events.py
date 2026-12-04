"""应用全局 Qt 事件总线，用于解耦服务层与各 UI 模块之间的状态同步。"""

from PySide6.QtCore import QObject, Signal


class AppEventBus(QObject):
    """集中定义业务变更信号，所有信号均通过 Qt 信号槽机制分发。"""

    # 任务相关信号
    tasks_changed = Signal()
    task_created = Signal(int)
    task_updated = Signal(int)
    task_deleted = Signal(int)

    # 桌面便签相关信号
    notes_changed = Signal()
    note_created = Signal(int)
    note_updated = Signal(int)
    note_deleted = Signal(int)
    note_visibility_changed = Signal(int, bool)

    # 设置相关信号
    settings_changed = Signal()
