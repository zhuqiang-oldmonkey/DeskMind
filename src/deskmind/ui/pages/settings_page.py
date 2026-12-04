"""系统设置页面（Linear 风格紧凑分组清单）。"""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deskmind.core.events import AppEventBus
from deskmind.services.settings_service import SettingsService
from deskmind.ui.icons import lucide_icon
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.ui.widgets.toggle_switch import ToggleSwitch


class SettingsPage(QWidget):
    """常规设置、主题说明、扩展模块入口与本地存储位置页面。"""

    navigate_requested = Signal(str)

    def __init__(
        self,
        settings_service: SettingsService,
        event_bus: AppEventBus,
        db_path: Path,
        log_dir: Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_service = settings_service
        self.event_bus = event_bus
        self.db_path = db_path
        self.log_dir = log_dir

        self._build_ui()
        self.event_bus.settings_changed.connect(self.load_settings)
        self.load_settings()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 18)
        root.setSpacing(14)

        # 1. 常规与便签行为卡片
        general_card = QFrame(self)
        general_card.setObjectName("SurfaceCard")
        g_layout = QVBoxLayout(general_card)
        g_layout.setContentsMargins(16, 14, 16, 14)
        g_layout.setSpacing(12)

        g_head = QHBoxLayout()
        g_title = QLabel("常规与便签行为", general_card)
        g_title.setObjectName("SectionTitle")
        save_btn = QPushButton("保存设置", general_card)
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(lucide_icon("check", "#FFFFFF", 13))
        save_btn.setIconSize(QSize(13, 13))
        save_btn.clicked.connect(self.save_settings)
        g_head.addWidget(g_title)
        g_head.addStretch(1)
        g_head.addWidget(save_btn)
        g_layout.addLayout(g_head)

        self.auto_start_check = ToggleSwitch(False, general_card)
        self.note_on_top_check = ToggleSwitch(True, general_card)
        self.minimize_tray_check = ToggleSwitch(True, general_card)

        g_layout.addLayout(
            self._setting_row(
                "开机自动启动（预留）",
                "记录自动启动偏好，后续阶段接入 Windows 启动项注册",
                self.auto_start_check,
                badge_text="未配置",
            )
        )
        g_layout.addWidget(self._hairline(general_card))
        g_layout.addLayout(
            self._setting_row(
                "新建桌面悬浮便签默认置顶",
                "启用后创建的桌面便签将默认保持在其他窗口最前端",
                self.note_on_top_check,
            )
        )
        g_layout.addWidget(self._hairline(general_card))
        g_layout.addLayout(
            self._setting_row(
                "关闭主窗口时隐藏到系统托盘",
                "点击关闭按钮最小化至右下角托盘继续保持便签提醒，不退出程序",
                self.minimize_tray_check,
            )
        )
        root.addWidget(general_card)

        # 2. 外观主题 & 模块状态并排卡片
        mid_row = QHBoxLayout()
        mid_row.setSpacing(14)

        theme_card = QFrame(self)
        theme_card.setObjectName("SurfaceCard")
        t_layout = QVBoxLayout(theme_card)
        t_layout.setContentsMargins(16, 14, 16, 14)
        t_layout.setSpacing(10)
        t_title = QLabel("界面主题", theme_card)
        t_title.setObjectName("SectionTitle")
        t_layout.addWidget(t_title)

        light_row = QHBoxLayout()
        light_row.addWidget(QLabel("现代浅色主题（Linear 风格）", theme_card), 1)
        light_badge = QLabel("当前启用", theme_card)
        light_badge.setObjectName("BadgeActive")
        light_row.addWidget(light_badge)
        t_layout.addLayout(light_row)

        dark_row = QHBoxLayout()
        dark_row.addWidget(QLabel("现代深色主题", theme_card), 1)
        dark_badge = QLabel("已预留", theme_card)
        dark_badge.setObjectName("BadgeUnconfigured")
        dark_row.addWidget(dark_badge)
        t_layout.addLayout(dark_row)
        t_layout.addStretch(1)

        mod_card = QFrame(self)
        mod_card.setObjectName("SurfaceCard")
        m_layout = QVBoxLayout(mod_card)
        m_layout.setContentsMargins(16, 14, 16, 14)
        m_layout.setSpacing(10)
        m_title = QLabel("第二阶段扩展模块", mod_card)
        m_title.setObjectName("SectionTitle")
        m_layout.addWidget(m_title)

        mon_row = QHBoxLayout()
        mon_row.addWidget(QLabel("聊天软件监控（微信 PC / QQ / 钉钉 / 飞书）", mod_card), 1)
        mon_btn = QPushButton("前往配置", mod_card)
        mon_btn.clicked.connect(lambda: self.navigate_requested.emit("monitor"))
        mon_row.addWidget(mon_btn)
        m_layout.addLayout(mon_row)

        ai_row = QHBoxLayout()
        ai_row.addWidget(QLabel("AI 消息识别（Gemini / Ollama）", mod_card), 1)
        ai_btn = QPushButton("前往配置", mod_card)
        ai_btn.clicked.connect(lambda: self.navigate_requested.emit("ai_settings"))
        ai_row.addWidget(ai_btn)
        m_layout.addLayout(ai_row)
        m_layout.addStretch(1)

        mid_row.addWidget(theme_card, 1)
        mid_row.addWidget(mod_card, 1)
        root.addLayout(mid_row)

        # 3. 本地数据存储信息卡片
        storage_card = QFrame(self)
        storage_card.setObjectName("SurfaceCard")
        s_layout = QVBoxLayout(storage_card)
        s_layout.setContentsMargins(16, 14, 16, 14)
        s_layout.setSpacing(10)

        s_head = QHBoxLayout()
        s_title = QLabel("本地数据库与日志", storage_card)
        s_title.setObjectName("SectionTitle")
        open_dir_btn = QPushButton("打开数据目录", storage_card)
        open_dir_btn.setIcon(lucide_icon("folder-open", t.text_secondary, 13))
        open_dir_btn.setIconSize(QSize(13, 13))
        open_dir_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.db_path.parent.parent))
            )
        )
        s_head.addWidget(s_title)
        s_head.addStretch(1)
        s_head.addWidget(open_dir_btn)
        s_layout.addLayout(s_head)

        s_form = QFormLayout()
        s_form.setSpacing(6)
        db_label = QLabel(str(self.db_path), storage_card)
        db_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        db_label.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        log_label = QLabel(str(self.log_dir), storage_card)
        log_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        log_label.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        s_form.addRow("SQLite 数据库", db_label)
        s_form.addRow("运行日志目录", log_label)
        s_layout.addLayout(s_form)

        root.addWidget(storage_card)
        root.addStretch(1)

    def _setting_row(
        self,
        title: str,
        subtitle: str,
        control: QWidget,
        badge_text: str = "",
    ) -> QHBoxLayout:
        t = LIGHT_TOKENS
        row = QHBoxLayout()
        row.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(2)
        t_lbl = QLabel(title, self)
        t_lbl.setStyleSheet(f"color: {t.text_primary}; font-size: 13px; font-weight: 500;")
        s_lbl = QLabel(subtitle, self)
        s_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 12px;")
        col.addWidget(t_lbl)
        col.addWidget(s_lbl)
        row.addLayout(col, 1)
        if badge_text:
            badge = QLabel(badge_text, self)
            badge.setObjectName("BadgeUnconfigured")
            row.addWidget(badge)
        row.addWidget(control)
        return row

    def _hairline(self, parent: QWidget) -> QFrame:
        line = QFrame(parent)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {LIGHT_TOKENS.border_hairline};")
        return line

    def load_settings(self) -> None:
        settings = self.settings_service.get_settings()
        self.auto_start_check.setChecked(settings.auto_start)
        self.note_on_top_check.setChecked(settings.note_default_on_top)
        self.minimize_tray_check.setChecked(settings.minimize_to_tray)

    def save_settings(self) -> None:
        settings = self.settings_service.get_settings()
        settings.auto_start = self.auto_start_check.isChecked()
        settings.note_default_on_top = self.note_on_top_check.isChecked()
        settings.minimize_to_tray = self.minimize_tray_check.isChecked()
        self.settings_service.save_settings(settings)
        QMessageBox.information(self, "已保存", "系统设置已保存到本地数据库。")
