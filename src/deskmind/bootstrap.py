"""应用启动组装器：负责初始化各层依赖并建立生命周期联动。"""

from pathlib import Path

from loguru import logger
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from deskmind.capture.controller import QuickCaptureController
from deskmind.collectors.manager import MonitorManager
from deskmind.core.config import get_app_data_dir, get_database_path, get_log_dir
from deskmind.core.events import AppEventBus
from deskmind.core.logger import setup_logger
from deskmind.database.connection import DatabaseManager
from deskmind.repositories.note_repository import NoteRepository
from deskmind.repositories.settings_repository import SettingsRepository
from deskmind.repositories.task_repository import TaskRepository
from deskmind.services.note_service import NoteService
from deskmind.services.settings_service import SettingsService
from deskmind.services.task_service import TaskService
from deskmind.ui.icons import create_app_icon
from deskmind.ui.main_window import MainWindow
from deskmind.ui.note_manager import StickyNoteManager
from deskmind.ui.tray import TrayController


class DeskMindApp:
    """DeskMind 桌面应用运行容器。"""

    def __init__(
        self,
        qt_app: QApplication,
        data_dir: Path | None = None,
    ) -> None:
        self.qt_app = qt_app
        self.data_dir = data_dir if data_dir is not None else get_app_data_dir()
        self.db_path = get_database_path(self.data_dir)
        self.log_dir = get_log_dir(self.data_dir)

        setup_logger(self.log_dir)

        # 1. 数据库初始化
        self.db_manager = DatabaseManager(self.db_path)
        self.db_manager.initialize()

        # 2. 仓储层
        self.task_repo = TaskRepository(self.db_manager)
        self.note_repo = NoteRepository(self.db_manager)
        self.settings_repo = SettingsRepository(self.db_manager)

        # 3. 事件总线与服务层
        self.event_bus = AppEventBus()
        self.task_service = TaskService(self.task_repo, self.event_bus)
        self.note_service = NoteService(
            self.note_repo, self.task_repo, self.settings_repo, self.event_bus
        )
        self.settings_service = SettingsService(self.settings_repo, self.event_bus)

        # 4. UI 图标、便签管理器、主窗口与托盘
        self.app_icon = create_app_icon(64)
        self.qt_app.setWindowIcon(self.app_icon)

        self.note_manager = StickyNoteManager(
            self.note_service, self.task_service, self.event_bus
        )
        self.monitor_manager = MonitorManager(self.settings_service, self.event_bus)
        self.quick_capture_controller = QuickCaptureController(
            settings_service=self.settings_service,
            task_service=self.task_service,
            note_manager=self.note_manager,
            event_bus=self.event_bus,
        )
        self.main_window = MainWindow(
            task_service=self.task_service,
            note_service=self.note_service,
            settings_service=self.settings_service,
            note_manager=self.note_manager,
            monitor_manager=self.monitor_manager,
            event_bus=self.event_bus,
            db_path=self.db_path,
            log_dir=self.log_dir,
            app_icon=self.app_icon,
            quick_capture_controller=self.quick_capture_controller,
        )
        self.tray = TrayController(self.app_icon)

        self._wire_signals()
        self._stopped = False

    def _wire_signals(self) -> None:
        self.tray.quick_capture_requested.connect(
            self.quick_capture_controller.trigger_capture
        )
        self.tray.show_main_requested.connect(self.main_window.show_and_activate)
        self.tray.hide_main_requested.connect(self.main_window.hide)
        self.tray.show_notes_requested.connect(self.note_manager.show_all_notes)
        self.tray.hide_notes_requested.connect(self.note_manager.hide_all_notes)
        self.tray.quit_requested.connect(self.shutdown)

        self.main_window.minimized_to_tray.connect(self.tray.notify_minimized_to_tray)
        self.main_window.quit_requested.connect(self.shutdown)

    def start(self) -> None:
        """启动主窗口、托盘并恢复可见的桌面便签。"""
        logger.info("启动 DeskMind 主界面与系统托盘")
        self.main_window.show()
        self.tray.show()
        self.note_manager.restore_visible_notes()

    def shutdown(self, quit_qt_app: bool = True) -> None:
        """安全退出应用，保持便签在数据库中的可见状态以便下次恢复。"""
        if self._stopped:
            return
        self._stopped = True
        logger.info("正在安全关闭 DeskMind...")
        self.quick_capture_controller.shutdown()
        self.monitor_manager.shutdown()
        QThreadPool.globalInstance().waitForDone(2000)
        self.main_window.set_force_quit(True)
        self.main_window.close()
        self.note_manager.close_all_windows()
        self.tray.hide()
        if quit_qt_app:
            self.qt_app.quit()
