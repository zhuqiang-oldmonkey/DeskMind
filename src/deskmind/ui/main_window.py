"""DeskMind 主窗口（Linear 侧边栏 + 紧凑顶部栏 + 多页面工作区）。"""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from deskmind.capture.controller import QuickCaptureController
from deskmind.collectors.manager import MonitorManager
from deskmind.core.config import APP_VERSION
from deskmind.core.events import AppEventBus
from deskmind.models.task import TaskStatus
from deskmind.services.note_service import NoteService
from deskmind.services.settings_service import SettingsService
from deskmind.services.task_service import TaskService
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.note_manager import StickyNoteManager
from deskmind.ui.pages.ai_settings_page import AiSettingsPage
from deskmind.ui.pages.dashboard_page import DashboardPage
from deskmind.ui.pages.monitor_page import MonitorPage
from deskmind.ui.pages.notes_page import NotesPage
from deskmind.ui.pages.settings_page import SettingsPage
from deskmind.ui.pages.tasks_page import TasksPage
from deskmind.ui.pages.today_page import TodayPage
from deskmind.ui.tokens import LIGHT_TOKENS, SIDEBAR_WIDTH, TOPBAR_HEIGHT
from deskmind.utils.datetime_utils import is_overdue, is_today

_PAGE_META: dict[str, tuple[str, str]] = {
    "dashboard": ("首页", "今日概览、任务动态与快捷工作台"),
    "tasks": ("我的任务", "统一管理全部工作任务与优先级"),
    "today": ("今日待办", "聚焦今天需要完成与逾期提醒的任务"),
    "notes": ("便签", "管理桌面悬浮便签的显示位置与置顶状态"),
    "monitor": ("软件监控", "全局快捷键截图本地 OCR 识别与指定软件窗口监控中心"),
    "ai_settings": ("AI 设置", "任务识别模型与服务连接配置（预留）"),
    "settings": ("系统设置", "通用行为偏好、主题与本地存储位置"),
}


class MainWindow(QMainWindow):
    """DeskMind 主窗口。"""

    minimized_to_tray = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        task_service: TaskService,
        note_service: NoteService,
        settings_service: SettingsService,
        note_manager: StickyNoteManager,
        monitor_manager: MonitorManager,
        event_bus: AppEventBus,
        db_path: Path,
        log_dir: Path,
        app_icon: QIcon,
        quick_capture_controller: QuickCaptureController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_service = task_service
        self.settings_service = settings_service
        self.event_bus = event_bus
        self._force_quit = False

        self.setWindowTitle("DeskMind - AI 桌面任务管家")
        self.setWindowIcon(app_icon)
        self.resize(1200, 750)
        self.setMinimumSize(980, 620)

        self._nav_buttons: dict[str, QPushButton] = {}
        self._nav_icons: dict[str, str] = {}
        self._page_indices: dict[str, int] = {}

        # 初始化全部 7 个页面
        self.dashboard_page = DashboardPage(task_service, note_manager, event_bus, self)
        self.tasks_page = TasksPage(task_service, note_manager, event_bus, self)
        self.today_page = TodayPage(task_service, note_manager, event_bus, self)
        self.notes_page = NotesPage(
            note_service, task_service, note_manager, event_bus, self
        )
        self.monitor_page = MonitorPage(
            settings_service,
            monitor_manager,
            event_bus,
            quick_capture_controller=quick_capture_controller,
            parent=self,
        )
        self.ai_settings_page = AiSettingsPage(settings_service, event_bus, self)
        self.settings_page = SettingsPage(
            settings_service, event_bus, db_path, log_dir, self
        )

        self._build_ui(app_icon)
        self._wire_page_actions()
        self.event_bus.tasks_changed.connect(self._update_notification_badge)
        self._update_notification_badge()
        self.switch_page("dashboard")

    def _build_ui(self, app_icon: QIcon) -> None:
        t = LIGHT_TOKENS
        central = QWidget(self)
        self.setCentralWidget(central)

        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 左侧 220px 导航栏
        sidebar = QFrame(central)
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(SIDEBAR_WIDTH)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 16, 12, 14)
        side_layout.setSpacing(4)

        # 顶部品牌标识
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 0, 4, 0)
        brand_row.setSpacing(10)
        logo_label = QLabel(sidebar)
        logo_label.setPixmap(app_icon.pixmap(30, 30))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_title = QLabel("DeskMind", sidebar)
        brand_title.setObjectName("BrandTitle")
        brand_sub = QLabel("桌面任务管家", sidebar)
        brand_sub.setObjectName("BrandSubtitle")
        brand_text.addWidget(brand_title)
        brand_text.addWidget(brand_sub)
        brand_row.addWidget(logo_label)
        brand_row.addLayout(brand_text, 1)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(12)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self.stack = QStackedWidget(central)

        work_label = QLabel("工作区", sidebar)
        work_label.setObjectName("NavSectionLabel")
        side_layout.addWidget(work_label)

        primary_nav = [
            ("dashboard", "首页", "home", self.dashboard_page),
            ("tasks", "我的任务", "check-square", self.tasks_page),
            ("today", "今日待办", "sun", self.today_page),
            ("notes", "便签", "sticky-note", self.notes_page),
        ]
        for key, label, icon_name, page in primary_nav:
            self._register_nav_item(side_layout, sidebar, key, label, icon_name, page)

        side_layout.addSpacing(10)
        ext_label = QLabel("扩展与能力", sidebar)
        ext_label.setObjectName("NavSectionLabel")
        side_layout.addWidget(ext_label)

        ext_nav = [
            ("monitor", "软件监控", "monitor", self.monitor_page),
            ("ai_settings", "AI 设置", "sparkles", self.ai_settings_page),
        ]
        for key, label, icon_name, page in ext_nav:
            self._register_nav_item(side_layout, sidebar, key, label, icon_name, page)

        side_layout.addStretch(1)

        # 底部固定：系统设置、运行状态、版本
        self._register_nav_item(
            side_layout, sidebar, "settings", "系统设置", "settings", self.settings_page
        )

        sep = QFrame(sidebar)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {t.border_hairline}; margin: 6px 4px;")
        side_layout.addWidget(sep)

        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(6, 2, 6, 0)
        footer_row.setSpacing(6)
        status_dot = QFrame(sidebar)
        status_dot.setFixedSize(7, 7)
        status_dot.setStyleSheet(f"background-color: {t.success}; border-radius: 3px;")
        status_lbl = QLabel("本地运行中", sidebar)
        status_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
        ver_lbl = QLabel(f"v{APP_VERSION}", sidebar)
        ver_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
        footer_row.addWidget(status_dot)
        footer_row.addWidget(status_lbl)
        footer_row.addStretch(1)
        footer_row.addWidget(ver_lbl)
        side_layout.addLayout(footer_row)

        # 右侧主区域：紧凑顶部栏 + 页面堆栈
        right_shell = QWidget(central)
        right_layout = QVBoxLayout(right_shell)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        topbar = QFrame(right_shell)
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(TOPBAR_HEIGHT)
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(20, 0, 20, 0)
        top_layout.setSpacing(12)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        self.topbar_title = QLabel("首页", topbar)
        self.topbar_title.setObjectName("TopBarTitle")
        self.topbar_subtitle = QLabel("", topbar)
        self.topbar_subtitle.setObjectName("TopBarSubtitle")
        title_row.addWidget(self.topbar_title)
        title_row.addWidget(self.topbar_subtitle)
        title_row.addStretch(1)

        # 全局搜索入口
        search_box = QFrame(topbar)
        search_box.setFixedHeight(30)
        search_box.setStyleSheet(
            f"QFrame {{ background-color: {t.bg_surface_subtle}; border: 1px solid {t.border_hairline}; "
            "border-radius: 7px; }}"
        )
        search_layout = QHBoxLayout(search_box)
        search_layout.setContentsMargins(8, 0, 8, 0)
        search_layout.setSpacing(6)
        search_icon = QLabel(search_box)
        search_icon.setPixmap(lucide_pixmap("search", t.text_muted, 14))
        self.global_search = QLineEdit(search_box)
        self.global_search.setPlaceholderText("搜索任务...")
        self.global_search.setFixedWidth(180)
        self.global_search.setStyleSheet("border: none; background: transparent; padding: 4px 0px;")
        self.global_search.textChanged.connect(self._on_global_search_changed)
        search_layout.addWidget(search_icon)
        search_layout.addWidget(self.global_search)

        # 通知入口按钮
        self.notify_btn = QPushButton("提醒", topbar)
        self.notify_btn.setIcon(lucide_icon("bell", t.text_secondary, 14))
        self.notify_btn.setIconSize(QSize(14, 14))
        self.notify_btn.setToolTip("查看逾期与今日待办提醒")
        self.notify_btn.clicked.connect(self._show_notifications_menu)

        # 新建任务按钮
        self.topbar_new_btn = QPushButton("新建任务", topbar)
        self.topbar_new_btn.setObjectName("PrimaryButton")
        self.topbar_new_btn.setIcon(lucide_icon("plus", "#FFFFFF", 14))
        self.topbar_new_btn.setIconSize(QSize(14, 14))
        self.topbar_new_btn.clicked.connect(self._create_task_from_topbar)

        top_layout.addLayout(title_row, 1)
        top_layout.addWidget(search_box)
        top_layout.addWidget(self.notify_btn)
        top_layout.addWidget(self.topbar_new_btn)

        right_layout.addWidget(topbar)
        right_layout.addWidget(self.stack, 1)

        root_layout.addWidget(sidebar)
        root_layout.addWidget(right_shell, 1)

    def _register_nav_item(
        self,
        parent_layout: QVBoxLayout,
        sidebar: QWidget,
        key: str,
        label: str,
        icon_name: str,
        page: QWidget,
    ) -> None:
        idx = self.stack.addWidget(page)
        self._page_indices[key] = idx
        self._nav_icons[key] = icon_name

        btn = QPushButton(f"  {label}", sidebar)
        btn.setObjectName("NavButton")
        btn.setCheckable(True)
        btn.setIcon(lucide_icon(icon_name, LIGHT_TOKENS.text_secondary, 16))
        btn.setIconSize(QSize(16, 16))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _checked=False, k=key: self.switch_page(k))
        self._nav_group.addButton(btn)
        self._nav_buttons[key] = btn
        parent_layout.addWidget(btn)

    def _wire_page_actions(self) -> None:
        self.dashboard_page.create_task_requested.connect(self._create_task_from_topbar)
        self.dashboard_page.open_tasks_requested.connect(lambda: self.switch_page("tasks"))
        self.dashboard_page.open_today_requested.connect(lambda: self.switch_page("today"))
        self.settings_page.navigate_requested.connect(self.switch_page)

    def _create_task_from_topbar(self) -> None:
        self.switch_page("tasks")
        self.tasks_page.open_create_dialog()

    def _on_global_search_changed(self, text: str) -> None:
        if text.strip() and self.current_page_key() != "tasks":
            self.switch_page("tasks")
        self.tasks_page.set_search_keyword(text)

    def _update_notification_badge(self) -> None:
        tasks = self.task_service.list_tasks()
        overdue_cnt = 0
        today_cnt = 0
        for task in tasks:
            is_open = task.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)
            if is_overdue(task.due_at, is_open=is_open):
                overdue_cnt += 1
            elif is_open and is_today(task.due_at):
                today_cnt += 1
        total = overdue_cnt + today_cnt
        self.notify_btn.setText(f"提醒 ({total})" if total > 0 else "提醒")

    def _show_notifications_menu(self) -> None:
        menu = QMenu(self)
        tasks = self.task_service.list_tasks()
        alerts = [
            task
            for task in tasks
            if task.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)
            and (is_overdue(task.due_at, is_open=True) or is_today(task.due_at))
        ]
        if not alerts:
            empty_act = QAction("暂无逾期或今日到期任务", menu)
            empty_act.setEnabled(False)
            menu.addAction(empty_act)
        else:
            for task in alerts[:8]:
                prefix = "【逾期】" if is_overdue(task.due_at, is_open=True) else "【今日】"
                act = QAction(f"{prefix}{task.title}", menu)
                act.triggered.connect(lambda _checked=False: self.switch_page("today"))
                menu.addAction(act)
            menu.addSeparator()
            go_today = QAction("前往今日待办视图", menu)
            go_today.triggered.connect(lambda: self.switch_page("today"))
            menu.addAction(go_today)

        pos = self.notify_btn.mapToGlobal(self.notify_btn.rect().bottomLeft())
        menu.exec(pos)

    def switch_page(self, key: str) -> None:
        """切换到指定导航页并同步顶栏标题与图标激活色。"""
        idx = self._page_indices.get(key)
        if idx is None:
            return
        self.stack.setCurrentIndex(idx)
        t = LIGHT_TOKENS
        for k, btn in self._nav_buttons.items():
            is_active = k == key
            btn.setChecked(is_active)
            icon_color = t.accent_text if is_active else t.text_secondary
            btn.setIcon(lucide_icon(self._nav_icons[k], icon_color, 16))

        title, subtitle = _PAGE_META.get(key, ("DeskMind", ""))
        self.topbar_title.setText(title)
        self.topbar_subtitle.setText(subtitle)

    def current_page_key(self) -> str:
        """返回当前展示页面的键名。"""
        current_idx = self.stack.currentIndex()
        for key, idx in self._page_indices.items():
            if idx == current_idx:
                return key
        return "dashboard"

    def set_force_quit(self, value: bool) -> None:
        """设置是否绕过最小化托盘拦截直接关闭窗口。"""
        self._force_quit = value

    def show_and_activate(self) -> None:
        """恢复并激活主窗口到前台。"""
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:
        """默认点击关闭按钮时隐藏到系统托盘，除非强制退出或用户关闭该选项。"""
        if not self._force_quit and self.settings_service.get_settings().minimize_to_tray:
            event.ignore()
            self.hide()
            self.minimized_to_tray.emit()
            return
        event.accept()
        if not self._force_quit:
            self.quit_requested.emit()
