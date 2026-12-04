"""端到端 UI 与应用生命周期冒烟测试，覆盖第一阶段全部 12 项验收标准及重设计交互。"""

from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from deskmind.bootstrap import DeskMindApp
from deskmind.models.task import TaskCreate, TaskPriority, TaskStatus, TaskUpdate
from deskmind.ui.theme import LIGHT_STYLESHEET


def _get_or_create_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["deskmind-test"])
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(LIGHT_STYLESHEET)
    return app


def test_full_stage1_ui_workflow_and_restart_persistence(
    isolated_data_dir: Path,
) -> None:
    """验证启动、主窗口、7页导航、任务CRUD、悬浮便签拖动置顶不抢焦点、托盘显隐及重启持久化。"""
    qt_app = _get_or_create_qapp()

    # 1 & 2: 启动并显示主窗口，验证全部 7 个导航页面可切换
    app1 = DeskMindApp(qt_app, data_dir=isolated_data_dir)
    app1.start()
    qt_app.processEvents()

    assert app1.main_window.isVisible() is True
    for key in (
        "tasks",
        "today",
        "notes",
        "monitor",
        "ai_settings",
        "settings",
        "dashboard",
    ):
        app1.main_window.switch_page(key)
        assert app1.main_window.current_page_key() == key

    # 3: 新增任务
    t1 = app1.task_service.create_task(
        TaskCreate(
            title="UI 验证任务 A",
            description="测试编辑、完成与便签功能",
            priority=TaskPriority.HIGH,
        )
    )
    t2 = app1.task_service.create_task(
        TaskCreate(
            title="待删除临时任务 B",
            priority=TaskPriority.LOW,
        )
    )
    qt_app.processEvents()
    assert app1.main_window.tasks_page.visible_task_count() == 2

    # 顶栏全局搜索联动筛选
    app1.main_window.global_search.setText("任务 A")
    qt_app.processEvents()
    assert app1.main_window.current_page_key() == "tasks"
    assert app1.main_window.tasks_page.visible_task_count() == 1
    app1.main_window.global_search.clear()
    qt_app.processEvents()
    assert app1.main_window.tasks_page.visible_task_count() == 2

    # 4: 编辑任务
    app1.task_service.update_task(
        t1.id, TaskUpdate(title="UI 验证任务 A（已编辑）", priority=TaskPriority.URGENT)
    )
    qt_app.processEvents()
    edited_t1 = app1.task_service.get_task(t1.id)
    assert edited_t1 is not None
    assert edited_t1.title == "UI 验证任务 A（已编辑）"

    # 5: 删除任务
    assert app1.task_service.delete_task(t2.id) is True
    qt_app.processEvents()
    assert app1.main_window.tasks_page.visible_task_count() == 1

    # 6: 标记任务完成
    app1.task_service.complete_task(t1.id)
    qt_app.processEvents()
    completed_t1 = app1.task_service.get_task(t1.id)
    assert completed_t1 is not None
    assert completed_t1.status == TaskStatus.COMPLETED

    # 验证软件监控 ToggleSwitch 交互保持可用
    app1.main_window.monitor_page.master_check.setChecked(True)
    assert app1.main_window.monitor_page.master_check.isChecked() is True

    # 7, 8, 9: 创建桌面悬浮便签、验证置顶与不抢焦点属性、模拟拖动和折叠
    note_item = app1.note_manager.open_or_show_for_task(t1.id)
    qt_app.processEvents()
    win = app1.note_manager.active_windows()[note_item.note.id]
    assert win.isVisible() is True
    assert bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) is True
    assert bool(win.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus) is True
    assert win.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating) is True

    start_pos = win.pos()
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPoint(20, 12),
        win.mapToGlobal(QPoint(20, 12)),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPoint(60, 52),
        win.mapToGlobal(QPoint(60, 52)),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        QPoint(60, 52),
        win.mapToGlobal(QPoint(60, 52)),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.mousePressEvent(press)
    win.mouseMoveEvent(move)
    win.mouseReleaseEvent(release)
    qt_app.processEvents()

    moved_note = app1.note_service.get_note_with_task(note_item.note.id)
    assert moved_note is not None
    assert (moved_note.note.pos_x, moved_note.note.pos_y) != (
        start_pos.x(),
        start_pos.y(),
    )

    win.collapse_btn.click()
    qt_app.processEvents()
    collapsed_note = app1.note_service.get_note_with_task(note_item.note.id)
    assert collapsed_note is not None
    assert collapsed_note.note.is_collapsed is True

    # 10: 关闭便签只隐藏，不删除任务
    win.close_btn.click()
    qt_app.processEvents()
    assert win.isVisible() is False
    assert app1.task_service.get_task(t1.id) is not None

    # 11: 托盘显示与隐藏主窗口、显示所有便签
    app1.tray.hide_main_requested.emit()
    qt_app.processEvents()
    assert app1.main_window.isVisible() is False

    app1.tray.show_main_requested.emit()
    qt_app.processEvents()
    assert app1.main_window.isVisible() is True

    app1.tray.show_notes_requested.emit()
    qt_app.processEvents()
    assert app1.note_manager.active_windows()[note_item.note.id].isVisible() is True

    # 12: 重启后任务和便签状态仍然存在
    app1.shutdown(quit_qt_app=False)
    qt_app.processEvents()

    app2 = DeskMindApp(qt_app, data_dir=isolated_data_dir)
    app2.start()
    qt_app.processEvents()

    persisted_task = app2.task_service.get_task(t1.id)
    assert persisted_task is not None
    assert persisted_task.title == "UI 验证任务 A（已编辑）"
    assert persisted_task.status == TaskStatus.COMPLETED
    assert note_item.note.id in app2.note_manager.active_windows()
    assert app2.note_manager.active_windows()[note_item.note.id].isVisible() is True

    app2.shutdown(quit_qt_app=False)
    qt_app.processEvents()
