"""桌面悬浮便签窗口生命周期管理器。"""

from loguru import logger
from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication

from deskmind.core.events import AppEventBus
from deskmind.models.note import StickyNoteWithTask
from deskmind.services.note_service import NoteService
from deskmind.services.task_service import TaskService
from deskmind.ui.widgets.sticky_note_window import StickyNoteWindow


class StickyNoteManager(QObject):
    """负责多个桌面悬浮便签窗口的创建、同步、显隐与位置持久化。"""

    def __init__(
        self,
        note_service: NoteService,
        task_service: TaskService,
        event_bus: AppEventBus,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.note_service = note_service
        self.task_service = task_service
        self.event_bus = event_bus
        self._windows: dict[int, StickyNoteWindow] = {}

        self.event_bus.task_updated.connect(self._on_task_updated)
        self.event_bus.task_deleted.connect(self._on_task_deleted)
        self.event_bus.note_created.connect(self._on_note_created_or_updated)
        self.event_bus.note_updated.connect(self._on_note_created_or_updated)
        self.event_bus.note_deleted.connect(self._on_note_deleted)
        self.event_bus.note_visibility_changed.connect(self._on_note_visibility_changed)

    def active_windows(self) -> dict[int, StickyNoteWindow]:
        """返回当前管理中的便签窗口字典副本。"""
        return dict(self._windows)

    def compute_next_default_position(self) -> tuple[int, int]:
        """在屏幕右上角以瀑布式错开计算新便签的默认坐标。"""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return (120, 120)
        avail = screen.availableGeometry()
        index = len(self.note_service.list_notes_with_tasks())
        offset = (index % 6) * 32
        x = max(avail.left() + 20, avail.right() - 330 - offset)
        y = avail.top() + 36 + offset
        return (x, y)

    def open_or_show_for_task(self, task_id: int) -> StickyNoteWithTask:
        """为任务打开或恢复悬浮便签窗口。"""
        existing = self.note_service.get_note_by_task_id(task_id)
        if existing is None:
            pos_x, pos_y = self.compute_next_default_position()
            item = self.note_service.create_or_show_note_for_task(
                task_id=task_id, pos_x=pos_x, pos_y=pos_y
            )
        else:
            item = self.note_service.create_or_show_note_for_task(task_id=task_id)
        self._ensure_window(item, show_window=True)
        return item

    def restore_visible_notes(self) -> None:
        """程序启动时恢复上次处于显示状态的便签窗口。"""
        for item in self.note_service.list_visible_notes_with_tasks():
            self._ensure_window(item, show_window=True)

    def show_all_notes(self) -> None:
        """显示所有已创建便签。"""
        self.note_service.set_all_visibility(True)
        for item in self.note_service.list_visible_notes_with_tasks():
            self._ensure_window(item, show_window=True)

    def hide_all_notes(self) -> None:
        """隐藏所有桌面便签（不删除便签和任务）。"""
        self.note_service.set_all_visibility(False)
        for win in self._windows.values():
            win.hide()

    def close_all_windows(self) -> None:
        """应用退出时销毁全部便签窗口，但不覆盖数据库中的 is_visible 状态。"""
        for win in list(self._windows.values()):
            win.close()
            win.deleteLater()
        self._windows.clear()

    def _ensure_window(
        self, item: StickyNoteWithTask, show_window: bool = True
    ) -> StickyNoteWindow:
        note_id = item.note.id
        win = self._windows.get(note_id)
        if win is None:
            win = StickyNoteWindow(item)
            win.complete_requested.connect(self._handle_complete_requested)
            win.close_requested.connect(self._handle_close_requested)
            win.position_changed.connect(self._handle_position_changed)
            win.collapsed_changed.connect(self._handle_collapsed_changed)
            self._windows[note_id] = win
        else:
            win.refresh_data(item)
            if (win.x(), win.y()) != (item.note.pos_x, item.note.pos_y):
                win.move(item.note.pos_x, item.note.pos_y)

        if show_window and item.note.is_visible:
            win.show()
            win.raise_()
        elif not item.note.is_visible:
            win.hide()
        return win

    def _handle_complete_requested(self, task_id: int) -> None:
        try:
            self.task_service.complete_task(task_id)
        except Exception:  # noqa: BLE001
            logger.exception(f"便签快捷完成任务 #{task_id} 失败")

    def _handle_close_requested(self, note_id: int) -> None:
        try:
            self.note_service.set_visibility(note_id, False)
        except Exception:  # noqa: BLE001
            logger.exception(f"隐藏便签 #{note_id} 失败")

    def _handle_position_changed(self, note_id: int, x: int, y: int) -> None:
        try:
            self.note_service.update_position(note_id, x, y)
        except Exception:  # noqa: BLE001
            logger.exception(f"更新便签 #{note_id} 坐标失败")

    def _handle_collapsed_changed(self, note_id: int, collapsed: bool) -> None:
        try:
            self.note_service.update_collapsed(note_id, collapsed)
        except Exception:  # noqa: BLE001
            logger.exception(f"更新便签 #{note_id} 折叠状态失败")

    def _on_task_updated(self, task_id: int) -> None:
        item = self.note_service.get_note_by_task_id(task_id)
        if item is None:
            return
        win = self._windows.get(item.note.id)
        if win is not None:
            win.refresh_data(item)

    def _on_task_deleted(self, task_id: int) -> None:
        for note_id, win in list(self._windows.items()):
            if win.task_id == task_id:
                win.close()
                win.deleteLater()
                self._windows.pop(note_id, None)

    def _on_note_created_or_updated(self, note_id: int) -> None:
        item = self.note_service.get_note_with_task(note_id)
        if item is None:
            return
        if item.note.is_visible:
            self._ensure_window(item, show_window=True)
        elif note_id in self._windows:
            self._windows[note_id].refresh_data(item)
            self._windows[note_id].hide()

    def _on_note_deleted(self, note_id: int) -> None:
        win = self._windows.pop(note_id, None)
        if win is not None:
            win.close()
            win.deleteLater()

    def _on_note_visibility_changed(self, note_id: int, is_visible: bool) -> None:
        if is_visible:
            item = self.note_service.get_note_with_task(note_id)
            if item is not None:
                self._ensure_window(item, show_window=True)
        else:
            win = self._windows.get(note_id)
            if win is not None:
                win.hide()
