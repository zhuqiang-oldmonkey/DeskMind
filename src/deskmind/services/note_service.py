"""桌面悬浮便签核心业务逻辑。"""

from loguru import logger

from deskmind.core.events import AppEventBus
from deskmind.models.note import (
    StickyNote,
    StickyNoteCreate,
    StickyNoteUpdate,
    StickyNoteWithTask,
)
from deskmind.repositories.note_repository import NoteRepository
from deskmind.repositories.settings_repository import SettingsRepository
from deskmind.repositories.task_repository import TaskRepository


class NoteService:
    """管理桌面便签的创建、显隐、位置、置顶及与任务的关联同步。"""

    def __init__(
        self,
        note_repo: NoteRepository,
        task_repo: TaskRepository,
        settings_repo: SettingsRepository,
        event_bus: AppEventBus | None = None,
    ) -> None:
        self.note_repo = note_repo
        self.task_repo = task_repo
        self.settings_repo = settings_repo
        self.event_bus = event_bus

    def _default_always_on_top(self) -> bool:
        raw = self.settings_repo.get_all().get("note_default_on_top")
        if raw is None:
            return True
        return raw.lower() in ("1", "true", "yes")

    def create_or_show_note_for_task(
        self,
        task_id: int,
        pos_x: int | None = None,
        pos_y: int | None = None,
        always_on_top: bool | None = None,
    ) -> StickyNoteWithTask:
        """为任务创建便签；若已存在则恢复显示并可选更新位置。"""
        task = self.task_repo.get_by_id(task_id)
        if task is None:
            raise ValueError(f"任务 #{task_id} 不存在，无法创建便签")

        existing = self.note_repo.get_by_task_id(task_id)
        if existing is not None:
            patch = StickyNoteUpdate(
                is_visible=True,
                pos_x=pos_x,
                pos_y=pos_y,
                always_on_top=always_on_top,
            )
            updated = self.note_repo.update(existing.id, patch)
            assert updated is not None
            logger.info(f"恢复显示便签 #{updated.id} (任务 #{task_id})")
            if self.event_bus is not None:
                self.event_bus.note_updated.emit(updated.id)
                self.event_bus.note_visibility_changed.emit(updated.id, True)
                self.event_bus.notes_changed.emit()
            return StickyNoteWithTask(note=updated, task=task)

        resolved_on_top = (
            always_on_top
            if always_on_top is not None
            else self._default_always_on_top()
        )
        created = self.note_repo.create(
            StickyNoteCreate(
                task_id=task_id,
                pos_x=pos_x if pos_x is not None else 120,
                pos_y=pos_y if pos_y is not None else 120,
                is_visible=True,
                always_on_top=resolved_on_top,
            )
        )
        logger.info(f"创建桌面便签 #{created.id} (任务 #{task_id})")
        if self.event_bus is not None:
            self.event_bus.note_created.emit(created.id)
            self.event_bus.notes_changed.emit()
        return StickyNoteWithTask(note=created, task=task)

    def update_position(self, note_id: int, pos_x: int, pos_y: int) -> StickyNote:
        """保存便签在桌面上的屏幕坐标。"""
        updated = self.note_repo.update(
            note_id, StickyNoteUpdate(pos_x=pos_x, pos_y=pos_y)
        )
        if updated is None:
            raise ValueError(f"便签 #{note_id} 不存在")
        if self.event_bus is not None:
            self.event_bus.note_updated.emit(updated.id)
            self.event_bus.notes_changed.emit()
        return updated

    def update_collapsed(self, note_id: int, is_collapsed: bool) -> StickyNote:
        """保存便签的展开/收起状态。"""
        updated = self.note_repo.update(
            note_id, StickyNoteUpdate(is_collapsed=is_collapsed)
        )
        if updated is None:
            raise ValueError(f"便签 #{note_id} 不存在")
        if self.event_bus is not None:
            self.event_bus.note_updated.emit(updated.id)
            self.event_bus.notes_changed.emit()
        return updated

    def update_always_on_top(self, note_id: int, always_on_top: bool) -> StickyNote:
        """切换便签是否始终置顶。"""
        updated = self.note_repo.update(
            note_id, StickyNoteUpdate(always_on_top=always_on_top)
        )
        if updated is None:
            raise ValueError(f"便签 #{note_id} 不存在")
        if self.event_bus is not None:
            self.event_bus.note_updated.emit(updated.id)
            self.event_bus.notes_changed.emit()
        return updated

    def set_visibility(self, note_id: int, is_visible: bool) -> StickyNote:
        """切换便签显隐状态（关闭便签仅隐藏窗口，绝不删除关联任务）。"""
        updated = self.note_repo.update(
            note_id, StickyNoteUpdate(is_visible=is_visible)
        )
        if updated is None:
            raise ValueError(f"便签 #{note_id} 不存在")
        logger.info(f"便签 #{note_id} 可见状态变更为: {is_visible}")
        if self.event_bus is not None:
            self.event_bus.note_visibility_changed.emit(updated.id, is_visible)
            self.event_bus.notes_changed.emit()
        return updated

    def set_all_visibility(self, is_visible: bool) -> int:
        """批量显示或隐藏全部已创建的便签。"""
        notes = self.note_repo.list_all()
        count = self.note_repo.set_all_visibility(is_visible)
        if self.event_bus is not None:
            for note in notes:
                self.event_bus.note_visibility_changed.emit(note.id, is_visible)
            self.event_bus.notes_changed.emit()
        return count

    def delete_note(self, note_id: int) -> bool:
        """删除便签记录本身（绝不删除关联任务）。"""
        deleted = self.note_repo.delete(note_id)
        if deleted:
            logger.info(f"删除便签记录 #{note_id}（关联任务保留）")
            if self.event_bus is not None:
                self.event_bus.note_deleted.emit(note_id)
                self.event_bus.notes_changed.emit()
        return deleted

    def get_note_with_task(self, note_id: int) -> StickyNoteWithTask | None:
        """查询便签及其关联任务。"""
        note = self.note_repo.get_by_id(note_id)
        if note is None:
            return None
        task = self.task_repo.get_by_id(note.task_id)
        if task is None:
            return None
        return StickyNoteWithTask(note=note, task=task)

    def get_note_by_task_id(self, task_id: int) -> StickyNoteWithTask | None:
        """按任务 ID 查询关联便签。"""
        note = self.note_repo.get_by_task_id(task_id)
        if note is None:
            return None
        task = self.task_repo.get_by_id(note.task_id)
        if task is None:
            return None
        return StickyNoteWithTask(note=note, task=task)

    def list_notes_with_tasks(self) -> list[StickyNoteWithTask]:
        """获取全部便签及其关联任务列表。"""
        result: list[StickyNoteWithTask] = []
        for note in self.note_repo.list_all():
            task = self.task_repo.get_by_id(note.task_id)
            if task is not None:
                result.append(StickyNoteWithTask(note=note, task=task))
        return result

    def list_visible_notes_with_tasks(self) -> list[StickyNoteWithTask]:
        """获取当前应展示在桌面上的全部便签。"""
        result: list[StickyNoteWithTask] = []
        for note in self.note_repo.list_visible():
            task = self.task_repo.get_by_id(note.task_id)
            if task is not None:
                result.append(StickyNoteWithTask(note=note, task=task))
        return result
