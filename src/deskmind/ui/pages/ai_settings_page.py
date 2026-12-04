"""AI 模型设置页面（第二阶段预留入口：展示模型状态、连接状态与切换入口）。"""

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deskmind.core.events import AppEventBus
from deskmind.services.settings_service import SettingsService
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.tokens import LIGHT_TOKENS


class AiSettingsPage(QWidget):
    """预留 Gemini 与 Ollama 模型配置与切换入口（不发起网络请求）。"""

    def __init__(
        self,
        settings_service: SettingsService,
        event_bus: AppEventBus,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_service = settings_service
        self.event_bus = event_bus
        self._build_ui()
        self.event_bus.settings_changed.connect(self.load_settings)
        self.load_settings()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 18)
        root.setSpacing(14)

        # 顶部当前模型与连接状态条
        status_card = QFrame(self)
        status_card.setObjectName("SurfaceCard")
        s_layout = QHBoxLayout(status_card)
        s_layout.setContentsMargins(16, 12, 16, 12)
        s_layout.setSpacing(12)

        icon_lbl = QLabel(status_card)
        icon_lbl.setPixmap(lucide_pixmap("sparkles", t.accent, 18))

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self.active_model_label = QLabel("当前使用模型：未配置", status_card)
        self.active_model_label.setObjectName("SectionTitle")
        sub_lbl = QLabel(
            "第一阶段仅保留模型切换与本地参数存储，暂不发送推理或鉴权请求。",
            status_card,
        )
        sub_lbl.setObjectName("MutedLabel")
        info_col.addWidget(self.active_model_label)
        info_col.addWidget(sub_lbl)

        self.conn_badge = QLabel("服务连接状态：未连接", status_card)
        self.conn_badge.setObjectName("BadgeUnconfigured")

        self.provider_combo = QComboBox(status_card)
        self.provider_combo.addItem("暂不启用 AI", "none")
        self.provider_combo.addItem("Google Gemini", "gemini")
        self.provider_combo.addItem("Ollama 本地模型", "ollama")
        self.provider_combo.currentIndexChanged.connect(self._update_summary_text)

        save_btn = QPushButton("保存配置", status_card)
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(lucide_icon("check", "#FFFFFF", 13))
        save_btn.setIconSize(QSize(13, 13))
        save_btn.clicked.connect(self.save_settings)

        s_layout.addWidget(icon_lbl)
        s_layout.addLayout(info_col, 1)
        s_layout.addWidget(self.conn_badge)
        s_layout.addWidget(self.provider_combo)
        s_layout.addWidget(save_btn)
        root.addWidget(status_card)

        # 并排两张模型提供方配置卡
        cards_row = QHBoxLayout()
        cards_row.setSpacing(14)

        # Gemini 卡
        gemini_card = QFrame(self)
        gemini_card.setObjectName("SurfaceCard")
        g_layout = QVBoxLayout(gemini_card)
        g_layout.setContentsMargins(16, 14, 16, 14)
        g_layout.setSpacing(12)

        g_head = QHBoxLayout()
        g_icon = QLabel(gemini_card)
        g_icon.setPixmap(lucide_pixmap("sparkles", t.accent, 17))
        g_title = QLabel("Google Gemini", gemini_card)
        g_title.setObjectName("SectionTitle")
        self.g_status_badge = QLabel("未连接", gemini_card)
        self.g_status_badge.setObjectName("BadgeUnconfigured")
        g_use_btn = QPushButton("设为默认", gemini_card)
        g_use_btn.clicked.connect(lambda: self._select_provider("gemini"))
        g_head.addWidget(g_icon)
        g_head.addWidget(g_title)
        g_head.addStretch(1)
        g_head.addWidget(self.g_status_badge)
        g_head.addWidget(g_use_btn)
        g_layout.addLayout(g_head)

        g_desc = QLabel("云端多模态模型，适合复杂聊天上下文与意图抽取。", gemini_card)
        g_desc.setObjectName("MutedLabel")
        g_layout.addWidget(g_desc)

        g_form = QFormLayout()
        g_form.setSpacing(10)
        self.gemini_key_input = QLineEdit(gemini_card)
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key_input.setPlaceholderText("输入 Gemini API Key（预留）")
        self.gemini_model_input = QLineEdit(gemini_card)
        self.gemini_model_input.setPlaceholderText("gemini-2.0-flash")
        self.gemini_model_input.textChanged.connect(self._update_summary_text)
        g_form.addRow("API Key", self.gemini_key_input)
        g_form.addRow("模型名称", self.gemini_model_input)
        g_layout.addLayout(g_form)
        g_layout.addStretch(1)

        # Ollama 卡
        ollama_card = QFrame(self)
        ollama_card.setObjectName("SurfaceCard")
        o_layout = QVBoxLayout(ollama_card)
        o_layout.setContentsMargins(16, 14, 16, 14)
        o_layout.setSpacing(12)

        o_head = QHBoxLayout()
        o_icon = QLabel(ollama_card)
        o_icon.setPixmap(lucide_pixmap("cpu", t.info, 17))
        o_title = QLabel("Ollama 本地推理", ollama_card)
        o_title.setObjectName("SectionTitle")
        self.o_status_badge = QLabel("未连接", ollama_card)
        self.o_status_badge.setObjectName("BadgeUnconfigured")
        o_use_btn = QPushButton("设为默认", ollama_card)
        o_use_btn.clicked.connect(lambda: self._select_provider("ollama"))
        o_head.addWidget(o_icon)
        o_head.addWidget(o_title)
        o_head.addStretch(1)
        o_head.addWidget(self.o_status_badge)
        o_head.addWidget(o_use_btn)
        o_layout.addLayout(o_head)

        o_desc = QLabel("本地私有化模型服务，聊天消息不出本机更安全。", ollama_card)
        o_desc.setObjectName("MutedLabel")
        o_layout.addWidget(o_desc)

        o_form = QFormLayout()
        o_form.setSpacing(10)
        self.ollama_url_input = QLineEdit(ollama_card)
        self.ollama_url_input.setPlaceholderText("http://localhost:11434")
        self.ollama_model_input = QLineEdit(ollama_card)
        self.ollama_model_input.setPlaceholderText("qwen2.5:7b")
        self.ollama_model_input.textChanged.connect(self._update_summary_text)
        o_form.addRow("服务地址", self.ollama_url_input)
        o_form.addRow("本地模型", self.ollama_model_input)
        o_layout.addLayout(o_form)
        o_layout.addStretch(1)

        cards_row.addWidget(gemini_card, 1)
        cards_row.addWidget(ollama_card, 1)
        root.addLayout(cards_row)
        root.addStretch(1)

    def _select_provider(self, provider: str) -> None:
        idx = self.provider_combo.findData(provider)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)

    def _update_summary_text(self) -> None:
        provider = str(self.provider_combo.currentData() or "none")
        if provider == "gemini":
            model = self.gemini_model_input.text().strip() or "gemini-2.0-flash"
            self.active_model_label.setText(f"当前使用模型：Gemini · {model}")
            self.conn_badge.setText("服务连接状态：预留（未启用请求）")
        elif provider == "ollama":
            model = self.ollama_model_input.text().strip() or "qwen2.5:7b"
            self.active_model_label.setText(f"当前使用模型：Ollama · {model}")
            self.conn_badge.setText("服务连接状态：预留（未启用请求）")
        else:
            self.active_model_label.setText("当前使用模型：未配置")
            self.conn_badge.setText("服务连接状态：未连接")

    def load_settings(self) -> None:
        settings = self.settings_service.get_settings()
        idx = self.provider_combo.findData(settings.ai_provider)
        self.provider_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.gemini_key_input.setText(settings.gemini_api_key)
        self.gemini_model_input.setText(settings.gemini_model)
        self.ollama_url_input.setText(settings.ollama_base_url)
        self.ollama_model_input.setText(settings.ollama_model)
        self._update_summary_text()

    def save_settings(self) -> None:
        settings = self.settings_service.get_settings()
        settings.ai_provider = str(self.provider_combo.currentData() or "none")
        settings.gemini_api_key = self.gemini_key_input.text().strip()
        settings.gemini_model = self.gemini_model_input.text().strip() or "gemini-2.0-flash"
        settings.ollama_base_url = (
            self.ollama_url_input.text().strip() or "http://localhost:11434"
        )
        settings.ollama_model = self.ollama_model_input.text().strip() or "qwen2.5:7b"
        self.settings_service.save_settings(settings)
        QMessageBox.information(
            self,
            "已保存",
            "AI 模型预留配置已保存（当前阶段不会发起模型网络请求）。",
        )
