"""Windows 系统托盘控制器。"""

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


class TrayController(QObject):
    """管理桌面系统托盘图标、右键菜单与交互信号。"""

    show_main_requested = Signal()
    hide_main_requested = Signal()
    quick_capture_requested = Signal()
    show_notes_requested = Signal()
    hide_notes_requested = Signal()
    quit_requested = Signal()

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip("DeskMind - AI 桌面任务管家")
        self._notified_minimize = False

        self.menu = QMenu()
        self.action_quick_capture = QAction("快捷截图识别", self.menu)
        self.action_show_main = QAction("显示主窗口", self.menu)
        self.action_hide_main = QAction("隐藏主窗口", self.menu)
        self.action_show_notes = QAction("显示所有便签", self.menu)
        self.action_hide_notes = QAction("隐藏所有便签", self.menu)
        self.action_quit = QAction("退出程序", self.menu)

        self.action_quick_capture.triggered.connect(self.quick_capture_requested.emit)
        self.action_show_main.triggered.connect(self.show_main_requested.emit)
        self.action_hide_main.triggered.connect(self.hide_main_requested.emit)
        self.action_show_notes.triggered.connect(self.show_notes_requested.emit)
        self.action_hide_notes.triggered.connect(self.hide_notes_requested.emit)
        self.action_quit.triggered.connect(self.quit_requested.emit)

        self.menu.addAction(self.action_quick_capture)
        self.menu.addSeparator()
        self.menu.addAction(self.action_show_main)
        self.menu.addAction(self.action_hide_main)
        self.menu.addSeparator()
        self.menu.addAction(self.action_show_notes)
        self.menu.addAction(self.action_hide_notes)
        self.menu.addSeparator()
        self.menu.addAction(self.action_quit)

        self._tray.setContextMenu(self.menu)
        self._tray.activated.connect(self._on_activated)

    def show(self) -> None:
        """显示系统托盘图标。"""
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    def hide(self) -> None:
        """隐藏系统托盘图标。"""
        self._tray.hide()

    def notify_minimized_to_tray(self) -> None:
        """首次最小化到系统托盘时弹出提示气泡。"""
        if not self._notified_minimize and QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.showMessage(
                "DeskMind 仍在后台运行",
                "主窗口已隐藏到系统托盘，点击托盘图标可重新打开。",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
            self._notified_minimize = True

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_main_requested.emit()
