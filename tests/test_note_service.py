"""NoteService 桌面便签业务逻辑单元测试。"""

from deskmind.models.settings import AppSettings
from deskmind.models.task import TaskCreate
from deskmind.services.note_service import NoteService
from deskmind.services.settings_service import SettingsService
from deskmind.services.task_service import TaskService


def test_create_update_and_close_note_keeps_task(
    task_service: TaskService,
    note_service: NoteService,
    settings_service: SettingsService,
) -> None:
    """关闭或删除便签后，关联任务必须继续存在。"""
    settings_service.save_settings(AppSettings(note_default_on_top=True))
    task = task_service.create_task(TaskCreate(title="测试悬浮便签任务"))

    item = note_service.create_or_show_note_for_task(task.id, pos_x=300, pos_y=200)
    assert item.note.task_id == task.id
    assert item.note.is_visible is True
    assert item.note.always_on_top is True
    assert item.note.pos_x == 300
    assert item.note.pos_y == 200

    # 拖动与折叠
    moved = note_service.update_position(item.note.id, 640, 360)
    assert (moved.pos_x, moved.pos_y) == (640, 360)

    collapsed = note_service.update_collapsed(item.note.id, True)
    assert collapsed.is_collapsed is True

    # 关闭便签（仅隐藏）
    hidden = note_service.set_visibility(item.note.id, False)
    assert hidden.is_visible is False
    assert task_service.get_task(task.id) is not None
    assert len(note_service.list_visible_notes_with_tasks()) == 0
    assert len(note_service.list_notes_with_tasks()) == 1

    # 再次为同一任务显示便签，应复用记录而非重复插入
    restored = note_service.create_or_show_note_for_task(task.id)
    assert restored.note.id == item.note.id
    assert restored.note.is_visible is True

    # 删除便签记录，关联任务仍应存在
    assert note_service.delete_note(item.note.id) is True
    assert task_service.get_task(task.id) is not None


def test_set_all_visibility(
    task_service: TaskService, note_service: NoteService
) -> None:
    """验证批量显示和隐藏所有便签。"""
    t1 = task_service.create_task(TaskCreate(title="便签任务 1"))
    t2 = task_service.create_task(TaskCreate(title="便签任务 2"))
    note_service.create_or_show_note_for_task(t1.id)
    note_service.create_or_show_note_for_task(t2.id)

    assert len(note_service.list_visible_notes_with_tasks()) == 2
    note_service.set_all_visibility(False)
    assert len(note_service.list_visible_notes_with_tasks()) == 0
    note_service.set_all_visibility(True)
    assert len(note_service.list_visible_notes_with_tasks()) == 2
