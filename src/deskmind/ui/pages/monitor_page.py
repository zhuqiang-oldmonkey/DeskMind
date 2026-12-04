"""软件监控中心页面（第二阶段 2.2：聚焦微信 PC 4.x 局部 OCR 采集、ROI 预览与增量监听）。"""

from dataclasses import dataclass

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from deskmind.capture.controller import QuickCaptureController
from deskmind.capture.hotkey import (
    DEFAULT_CAPTURE_HOTKEY,
    HotkeyCheckResult,
    HotkeyStatus,
)
from deskmind.capture.ocr_service import ScreenshotOcrResult, check_ocr_engine_status
from deskmind.collectors.manager import MonitorManager
from deskmind.collectors.models import (
    AdapterReadResult,
    AppMonitorSnapshot,
    ConnectionState,
    IncrementalPollResult,
    MessageDirection,
    UIACapabilityLevel,
)
from deskmind.core.events import AppEventBus
from deskmind.services.settings_service import SettingsService
from deskmind.ui.icons import app_badge_pixmap, lucide_icon, lucide_pixmap
from deskmind.ui.tokens import LIGHT_TOKENS
from deskmind.ui.widgets.hotkey_edit_dialog import HotkeyEditDialog
from deskmind.ui.widgets.toggle_switch import ToggleSwitch
from deskmind.ui.widgets.wechat_roi_dialog import WeChatRoiDialog


@dataclass
class _AppCardRefs:
    """单个软件监控卡片的控件句柄集合。"""

    switch: ToggleSwitch
    run_badge: QLabel
    window_combo: QComboBox
    refresh_btn: QPushButton
    conn_badge: QLabel
    uia_badge: QLabel
    checked_time_lbl: QLabel
    status_lbl: QLabel
    connect_btn: QPushButton
    test_btn: QPushButton
    # 微信专项控制句柄（其他软件卡片保持简洁）
    roi_summary_lbl: QLabel | None = None
    roi_btn: QPushButton | None = None
    listen_btn: QPushButton | None = None
    pause_btn: QPushButton | None = None
    stop_btn: QPushButton | None = None


class MonitorPage(QWidget):
    """独立管理微信 PC、QQ、钉钉、飞书的运行检测、目标窗口绑定、ROI 预览与增量监听。"""

    def __init__(
        self,
        settings_service: SettingsService,
        monitor_manager: MonitorManager,
        event_bus: AppEventBus,
        parent: QWidget | None = None,
        quick_capture_controller: QuickCaptureController | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_service = settings_service
        self.monitor_manager = monitor_manager
        self.event_bus = event_bus
        self.quick_capture_controller = quick_capture_controller
        self.app_checks: dict[str, ToggleSwitch] = {}
        self._cards: dict[str, _AppCardRefs] = {}
        self._syncing_ui = False

        self._build_ui()

        self.event_bus.settings_changed.connect(self.load_settings)
        self.monitor_manager.snapshot_updated.connect(self._on_snapshot_updated)
        self.monitor_manager.read_test_completed.connect(self._on_read_test_completed)
        self.monitor_manager.incremental_poll_completed.connect(
            self._on_incremental_poll_completed
        )
        if self.quick_capture_controller is not None:
            self.quick_capture_controller.hotkey_status_changed.connect(
                self._render_hotkey_status
            )
            self.quick_capture_controller.capture_completed.connect(
                self._on_quick_capture_completed
            )
            self.quick_capture_controller.history_updated.connect(
                self._render_recent_capture_section
            )
        self.load_settings()

        # 启动后异步检测各软件运行状态与窗口列表（绝不阻塞 UI）
        self.monitor_manager.refresh_all_async()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        root = QVBoxLayout(content)
        root.setContentsMargins(20, 14, 20, 18)
        root.setSpacing(12)

        # 独立区域：全局快捷键截图识别设置与状态
        root.addWidget(self._build_quick_capture_card(content))

        # 顶部总控与隐私声明条
        top_card = QFrame(content)
        top_card.setObjectName("SurfaceCard")
        top_layout = QHBoxLayout(top_card)
        top_layout.setContentsMargins(16, 12, 16, 12)
        top_layout.setSpacing(12)

        icon_lbl = QLabel(top_card)
        icon_lbl.setPixmap(lucide_pixmap("monitor", t.accent, 18))

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        m_title = QLabel("软件监控总开关", top_card)
        m_title.setObjectName("SectionTitle")
        m_sub = QLabel(
            "仅读取已启用软件的指定目标窗口，截图仅存内存不落盘、不截全屏、不自动建任务、不记录正文日志。",
            top_card,
        )
        m_sub.setObjectName("MutedLabel")
        info_col.addWidget(m_title)
        info_col.addWidget(m_sub)

        self.refresh_all_btn = QPushButton("刷新全部", top_card)
        self.refresh_all_btn.setIcon(lucide_icon("refresh-cw", t.text_secondary, 13))
        self.refresh_all_btn.setIconSize(QSize(13, 13))
        self.refresh_all_btn.clicked.connect(self.monitor_manager.refresh_all_async)

        self.master_check = ToggleSwitch(False, top_card)
        self.master_check.toggled.connect(self._on_master_toggled)

        save_btn = QPushButton("保存配置", top_card)
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(lucide_icon("check", "#FFFFFF", 13))
        save_btn.setIconSize(QSize(13, 13))
        save_btn.clicked.connect(self.save_settings)

        top_layout.addWidget(icon_lbl)
        top_layout.addLayout(info_col, 1)
        top_layout.addWidget(self.refresh_all_btn)
        top_layout.addWidget(self.master_check)
        top_layout.addWidget(save_btn)
        root.addWidget(top_card)

        # 若检测到隔离桌面，给出透明提示条
        if not self.monitor_manager.desktop_context.is_default_desktop:
            banner = QFrame(content)
            banner.setObjectName("BannerInfo")
            b_layout = QHBoxLayout(banner)
            b_layout.setContentsMargins(14, 8, 14, 8)
            b_lbl = QLabel(self.monitor_manager.desktop_context.note, banner)
            b_lbl.setWordWrap(True)
            b_lbl.setStyleSheet(f"color: {t.accent_text}; font-size: 12px;")
            b_layout.addWidget(b_lbl)
            root.addWidget(banner)

        # 2x2 四个独立监控卡片
        grid = QGridLayout()
        grid.setSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        apps = [
            ("wechat", "monitor_wechat", "微信 PC"),
            ("qq", "monitor_qq", "QQ"),
            ("dingtalk", "monitor_dingtalk", "钉钉"),
            ("feishu", "monitor_feishu", "飞书"),
        ]

        for idx, (app_key, setting_key, name) in enumerate(apps):
            card = self._build_app_card(content, app_key, setting_key, name)
            grid.addWidget(card, idx // 2, idx % 2)

        root.addLayout(grid)

        # 底部本地读取与增量监听结果面板（只读本地内存展示）
        result_card = QFrame(content)
        result_card.setObjectName("SurfaceCard")
        r_layout = QVBoxLayout(result_card)
        r_layout.setContentsMargins(16, 12, 16, 12)
        r_layout.setSpacing(8)

        r_head = QHBoxLayout()
        r_icon = QLabel(result_card)
        r_icon.setPixmap(lucide_pixmap("activity", t.accent, 15))
        r_title = QLabel("本地读取与微信增量监听结果", result_card)
        r_title.setObjectName("SectionTitle")
        r_hint = QLabel("仅本地内存展示 · 首次监听自动建立历史基线 · 绝不上传云端", result_card)
        r_hint.setObjectName("MutedLabel")

        clear_btn = QPushButton("清空", result_card)
        clear_btn.setObjectName("GhostButton")
        clear_btn.clicked.connect(self._clear_diagnostic_output)

        r_head.addWidget(r_icon)
        r_head.addWidget(r_title)
        r_head.addWidget(r_hint)
        r_head.addStretch(1)
        r_head.addWidget(clear_btn)
        r_layout.addLayout(r_head)

        self.diag_output = QPlainTextEdit(result_card)
        self.diag_output.setReadOnly(True)
        self.diag_output.setMinimumHeight(140)
        self.diag_output.setMaximumHeight(220)
        self.diag_output.setPlaceholderText(
            "点击微信卡片的「测试读取」可单次验证单窗口 OCR 与方向/发送人/时间识别；点击「开始监听」后将先建立历史基线，后续仅在此追加新增消息。"
        )
        self.diag_output.setStyleSheet(
            f"background-color: {t.bg_surface_subtle}; border: 1px solid {t.border_hairline}; "
            f"border-radius: 7px; color: {t.text_primary}; font-size: 12px;"
        )
        r_layout.addWidget(self.diag_output)

        root.addWidget(result_card)
        root.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _build_quick_capture_card(self, parent: QWidget) -> QFrame:
        """构建独立的全局快捷键截图识别设置区域（不破坏原有软件监控卡片）。"""
        t = LIGHT_TOKENS
        card = QFrame(parent)
        card.setObjectName("SurfaceCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(10)

        # Row 1: 标题、隐私说明与快捷截图总开关
        head = QHBoxLayout()
        head.setSpacing(10)

        icon_lbl = QLabel(card)
        icon_lbl.setPixmap(lucide_pixmap("crop", t.accent, 18))

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        q_title = QLabel("快捷截图识别（全局快捷键）", card)
        q_title.setObjectName("SectionTitle")
        q_sub = QLabel(
            "按下全局快捷键后透明框选聊天消息区域，仅对选中区域做内存截图与本地 RapidOCR 识别，不落盘、不改剪贴板、不上传云端。",
            card,
        )
        q_sub.setObjectName("MutedLabel")
        q_sub.setWordWrap(True)
        title_col.addWidget(q_title)
        title_col.addWidget(q_sub)

        switch_lbl = QLabel("快捷截图总开关", card)
        switch_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px; font-weight: 500;")
        self.quick_capture_switch = ToggleSwitch(True, card)
        self.quick_capture_switch.toggled.connect(self._on_quick_capture_toggled)

        head.addWidget(icon_lbl)
        head.addLayout(title_col, 1)
        head.addWidget(switch_lbl)
        head.addWidget(self.quick_capture_switch)
        layout.addLayout(head)

        sep = QFrame(card)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {t.border_hairline};")
        layout.addWidget(sep)

        # Row 2: 当前快捷键 + 状态 + 修改/测试/立即截图
        hk_row = QHBoxLayout()
        hk_row.setSpacing(8)

        hk_icon = QLabel(card)
        hk_icon.setPixmap(lucide_pixmap("keyboard", t.text_secondary, 15))
        hk_lbl = QLabel("当前快捷键", card)
        hk_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")

        self.hotkey_value_badge = QLabel(DEFAULT_CAPTURE_HOTKEY, card)
        self.hotkey_value_badge.setStyleSheet(
            f"background-color: {t.bg_surface_subtle}; color: {t.text_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 6px; "
            "padding: 3px 10px; font-size: 12px; font-weight: 700;"
        )

        self.hotkey_state_badge = QLabel("未检测", card)
        self.hotkey_state_badge.setObjectName("BadgeUnconfigured")

        self.edit_hotkey_btn = QPushButton("修改快捷键", card)
        self.edit_hotkey_btn.setFixedHeight(27)
        self.edit_hotkey_btn.clicked.connect(self._on_edit_hotkey_clicked)

        self.test_hotkey_btn = QPushButton("测试快捷键", card)
        self.test_hotkey_btn.setFixedHeight(27)
        self.test_hotkey_btn.clicked.connect(self._on_test_hotkey_clicked)

        self.start_capture_btn = QPushButton("立即框选截图", card)
        self.start_capture_btn.setObjectName("PrimaryButton")
        self.start_capture_btn.setFixedHeight(27)
        self.start_capture_btn.clicked.connect(self._on_start_capture_clicked)

        hk_row.addWidget(hk_icon)
        hk_row.addWidget(hk_lbl)
        hk_row.addWidget(self.hotkey_value_badge)
        hk_row.addWidget(self.hotkey_state_badge)
        hk_row.addStretch(1)
        hk_row.addWidget(self.edit_hotkey_btn)
        hk_row.addWidget(self.test_hotkey_btn)
        hk_row.addWidget(self.start_capture_btn)
        layout.addLayout(hk_row)

        self.hotkey_feedback_lbl = QLabel("", card)
        self.hotkey_feedback_lbl.setObjectName("MutedLabel")
        self.hotkey_feedback_lbl.setWordWrap(True)
        layout.addWidget(self.hotkey_feedback_lbl)

        # Row 3: OCR 引擎状态 + 最近一次识别时间 + 截图与识别历史开关
        meta_row = QHBoxLayout()
        meta_row.setSpacing(10)

        ocr_lbl = QLabel("OCR 引擎", card)
        ocr_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        self.ocr_engine_badge = QLabel("检测中...", card)
        self.ocr_engine_badge.setObjectName("BadgeUnconfigured")

        self.last_capture_time_lbl = QLabel("最近一次识别：暂无", card)
        self.last_capture_time_lbl.setObjectName("MutedLabel")

        hist_lbl = QLabel("截图与识别历史", card)
        hist_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        self.capture_history_switch = ToggleSwitch(False, card)
        self.capture_history_switch.toggled.connect(self._on_capture_history_toggled)

        self.clear_history_btn = QPushButton("清空历史", card)
        self.clear_history_btn.setObjectName("GhostButton")
        self.clear_history_btn.setFixedHeight(24)
        self.clear_history_btn.clicked.connect(self._on_clear_capture_history)

        meta_row.addWidget(ocr_lbl)
        meta_row.addWidget(self.ocr_engine_badge)
        meta_row.addWidget(self.last_capture_time_lbl)
        meta_row.addStretch(1)
        meta_row.addWidget(hist_lbl)
        meta_row.addWidget(self.capture_history_switch)
        meta_row.addWidget(self.clear_history_btn)
        layout.addLayout(meta_row)

        # Row 4: 最近识别结果只读摘要区（仅本地内存展示，受历史开关控制）
        self.recent_capture_output = QPlainTextEdit(card)
        self.recent_capture_output.setReadOnly(True)
        self.recent_capture_output.setMinimumHeight(74)
        self.recent_capture_output.setMaximumHeight(130)
        self.recent_capture_output.setPlaceholderText(
            "按下 Ctrl+Alt+Q 框选聊天区域完成本地 OCR 后，此处将显示最近一次识别摘要（未开启识别历史时仅在弹窗中即时展示）。"
        )
        self.recent_capture_output.setStyleSheet(
            f"background-color: {t.bg_surface_subtle}; border: 1px solid {t.border_hairline}; "
            f"border-radius: 7px; color: {t.text_primary}; font-size: 12px;"
        )
        layout.addWidget(self.recent_capture_output)

        return card

    def _build_app_card(
        self,
        parent: QWidget,
        app_key: str,
        setting_key: str,
        name: str,
    ) -> QFrame:
        t = LIGHT_TOKENS
        card = QFrame(parent)
        card.setObjectName("SurfaceCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)

        # Row 1: 图标 + 名称 + 运行状态 + 独立启用开关
        head = QHBoxLayout()
        head.setSpacing(10)

        logo = QLabel(card)
        logo.setPixmap(app_badge_pixmap(app_key, 32))

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_lbl = QLabel(name, card)
        name_lbl.setStyleSheet(f"color: {t.text_primary}; font-size: 14px; font-weight: 600;")

        run_badge = QLabel("未检测", card)
        run_badge.setObjectName("BadgeUnconfigured")
        name_row.addWidget(name_lbl)
        name_row.addWidget(run_badge)
        name_row.addStretch(1)

        checked_lbl = QLabel("最近检测：未检测", card)
        checked_lbl.setObjectName("MutedLabel")
        title_col.addLayout(name_row)
        title_col.addWidget(checked_lbl)

        switch = ToggleSwitch(False, card)
        switch.toggled.connect(
            lambda checked, k=app_key: self._on_app_toggled(k, checked)
        )
        self.app_checks[setting_key] = switch

        head.addWidget(logo)
        head.addLayout(title_col, 1)
        head.addWidget(switch)
        layout.addLayout(head)

        # Row 2: 目标窗口选择 + 单软件刷新
        win_row = QHBoxLayout()
        win_row.setSpacing(6)
        win_lbl = QLabel("目标窗口", card)
        win_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")

        win_combo = QComboBox(card)
        win_combo.addItem("未发现可用窗口", None)
        win_combo.currentIndexChanged.connect(
            lambda _idx, k=app_key: self._on_window_selected(k)
        )

        refresh_btn = QPushButton(card)
        refresh_btn.setObjectName("GhostButton")
        refresh_btn.setFixedSize(28, 28)
        refresh_btn.setToolTip(f"刷新 {name} 进程与窗口")
        refresh_btn.setIcon(lucide_icon("refresh-cw", t.text_secondary, 13))
        refresh_btn.setIconSize(QSize(13, 13))
        refresh_btn.clicked.connect(
            lambda _checked=False, k=app_key: self.monitor_manager.refresh_app_async(k)
        )

        win_row.addWidget(win_lbl)
        win_row.addWidget(win_combo, 1)
        win_row.addWidget(refresh_btn)
        layout.addLayout(win_row)

        # Row 3: 连接状态 + 读取能力状态
        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)
        conn_badge = QLabel("状态：未连接", card)
        conn_badge.setObjectName("BadgeUnconfigured")
        conn_badge.setFixedHeight(22)
        uia_badge = QLabel("通道：未检测", card)
        uia_badge.setObjectName("BadgeUnconfigured")
        uia_badge.setFixedHeight(22)
        badge_row.addWidget(conn_badge)
        badge_row.addWidget(uia_badge)
        badge_row.addStretch(1)
        layout.addLayout(badge_row)

        # 微信专项行：动态 ROI 摘要与可视化预览入口
        roi_summary_lbl: QLabel | None = None
        roi_btn: QPushButton | None = None
        listen_btn: QPushButton | None = None
        pause_btn: QPushButton | None = None
        stop_btn: QPushButton | None = None

        if app_key == "wechat":
            roi_row = QHBoxLayout()
            roi_row.setSpacing(8)
            roi_summary_lbl = QLabel(self._format_roi_summary(), card)
            roi_summary_lbl.setObjectName("MutedLabel")
            roi_btn = QPushButton("调整与预览 ROI", card)
            roi_btn.setFixedHeight(26)
            roi_btn.clicked.connect(self._open_wechat_roi_dialog)
            roi_row.addWidget(roi_summary_lbl, 1)
            roi_row.addWidget(roi_btn)
            layout.addLayout(roi_row)

        layout.addStretch(1)

        sep = QFrame(card)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {t.border_hairline};")
        layout.addWidget(sep)

        # 状态提示文字
        status_lbl = QLabel("等待检测", card)
        status_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
        layout.addWidget(status_lbl)

        # 底部操作行
        foot = QHBoxLayout()
        foot.setSpacing(6)

        connect_btn = QPushButton("连接", card)
        connect_btn.setFixedHeight(27)
        connect_btn.clicked.connect(
            lambda _checked=False, k=app_key: self._on_connect_clicked(k)
        )

        test_btn = QPushButton("测试读取", card)
        test_btn.setFixedHeight(27)
        test_btn.clicked.connect(
            lambda _checked=False, k=app_key: self._on_test_read_clicked(k)
        )

        if app_key == "wechat":
            listen_btn = QPushButton("开始监听", card)
            listen_btn.setObjectName("PrimaryButton")
            listen_btn.setFixedHeight(27)
            listen_btn.clicked.connect(self._on_wechat_start_listen)

            pause_btn = QPushButton("暂停", card)
            pause_btn.setFixedHeight(27)
            pause_btn.setEnabled(False)
            pause_btn.clicked.connect(
                lambda: self.monitor_manager.pause_listening("wechat")
            )

            stop_btn = QPushButton("停止", card)
            stop_btn.setObjectName("DangerButton")
            stop_btn.setFixedHeight(27)
            stop_btn.setEnabled(False)
            stop_btn.clicked.connect(
                lambda: self.monitor_manager.stop_listening("wechat")
            )

            foot.addWidget(test_btn)
            foot.addStretch(1)
            foot.addWidget(listen_btn)
            foot.addWidget(pause_btn)
            foot.addWidget(stop_btn)
            # 保留 connect_btn 隐藏但可编程触发，确保 2.1 接口兼容
            connect_btn.setVisible(False)
        else:
            foot.addStretch(1)
            foot.addWidget(connect_btn)
            foot.addWidget(test_btn)

        layout.addLayout(foot)

        self._cards[app_key] = _AppCardRefs(
            switch=switch,
            run_badge=run_badge,
            window_combo=win_combo,
            refresh_btn=refresh_btn,
            conn_badge=conn_badge,
            uia_badge=uia_badge,
            checked_time_lbl=checked_lbl,
            status_lbl=status_lbl,
            connect_btn=connect_btn,
            test_btn=test_btn,
            roi_summary_lbl=roi_summary_lbl,
            roi_btn=roi_btn,
            listen_btn=listen_btn,
            pause_btn=pause_btn,
            stop_btn=stop_btn,
        )
        return card

    def _format_roi_summary(self) -> str:
        cfg = self.monitor_manager.get_wechat_roi()
        mode_map = {"auto": "自动布局", "main": "主窗口", "standalone": "独立聊天窗"}
        left, top, right, bottom = cfg.message_ratios(
            "standalone" if cfg.layout_mode == "standalone" else "main"
        )
        return (
            f"ROI：{mode_map.get(cfg.layout_mode, cfg.layout_mode)} · "
            f"X {int(left*100)}%~{int(right*100)}% / Y {int(top*100)}%~{int(bottom*100)}%"
        )

    def _open_wechat_roi_dialog(self) -> None:
        refs = self._cards["wechat"]
        hwnd = refs.window_combo.currentData()
        title_text = refs.window_combo.currentText()
        win_title = title_text.split(" [HWND:")[0] if hwnd is not None else "微信"
        dlg = WeChatRoiDialog(
            monitor_manager=self.monitor_manager,
            target_hwnd=hwnd,
            window_title=win_title,
            parent=self,
        )
        if dlg.exec() == WeChatRoiDialog.DialogCode.Accepted:
            if refs.roi_summary_lbl is not None:
                refs.roi_summary_lbl.setText(self._format_roi_summary())

    def load_settings(self) -> None:
        self._syncing_ui = True
        try:
            settings = self.settings_service.get_settings()
            self.quick_capture_switch.setChecked(settings.quick_capture_enabled)
            self.capture_history_switch.setChecked(settings.quick_capture_history_enabled)
            self.hotkey_value_badge.setText(
                settings.quick_capture_hotkey or DEFAULT_CAPTURE_HOTKEY
            )
            self.master_check.setChecked(settings.monitor_enabled)
            self.app_checks["monitor_wechat"].setChecked(settings.monitor_wechat)
            self.app_checks["monitor_qq"].setChecked(settings.monitor_qq)
            self.app_checks["monitor_dingtalk"].setChecked(settings.monitor_dingtalk)
            self.app_checks["monitor_feishu"].setChecked(settings.monitor_feishu)
            wechat_refs = self._cards.get("wechat")
            if wechat_refs and wechat_refs.roi_summary_lbl is not None:
                wechat_refs.roi_summary_lbl.setText(self._format_roi_summary())
        finally:
            self._syncing_ui = False

        self._render_ocr_engine_status()
        if self.quick_capture_controller is not None:
            self._render_hotkey_status(self.quick_capture_controller.get_hotkey_status())
        else:
            self._render_hotkey_status(
                HotkeyCheckResult(
                    ok=False,
                    status=HotkeyStatus.DISABLED,
                    shortcut=self.hotkey_value_badge.text(),
                    message="未绑定快捷截图控制器",
                )
            )
        self._render_recent_capture_section()

        for key, snap in self.monitor_manager.get_all_snapshots().items():
            self._render_snapshot(key, snap)

    def save_settings(self) -> None:
        settings = self.settings_service.get_settings()
        settings.quick_capture_enabled = self.quick_capture_switch.isChecked()
        settings.quick_capture_history_enabled = self.capture_history_switch.isChecked()
        settings.monitor_enabled = self.master_check.isChecked()
        settings.monitor_wechat = self.app_checks["monitor_wechat"].isChecked()
        settings.monitor_qq = self.app_checks["monitor_qq"].isChecked()
        settings.monitor_dingtalk = self.app_checks["monitor_dingtalk"].isChecked()
        settings.monitor_feishu = self.app_checks["monitor_feishu"].isChecked()
        self.settings_service.save_settings(settings)
        if self.quick_capture_controller is not None:
            self.quick_capture_controller.apply_settings()
        QMessageBox.information(
            self,
            "已保存",
            "监控中心与快捷截图配置已保存。",
        )

    def _render_ocr_engine_status(self) -> None:
        t = LIGHT_TOKENS
        status = (
            self.quick_capture_controller.get_ocr_engine_status()
            if self.quick_capture_controller is not None
            else check_ocr_engine_status()
        )
        if status.available:
            self.ocr_engine_badge.setText(f"{status.engine_name} · {status.status_label}")
            self.ocr_engine_badge.setStyleSheet(
                f"background-color: {t.success_soft}; color: {t.success}; "
                "border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )
        else:
            self.ocr_engine_badge.setText(
                f"RapidOCR {status.status_label}（{status.install_hint}）"
            )
            self.ocr_engine_badge.setStyleSheet(
                f"background-color: {t.danger_soft}; color: {t.danger}; "
                "border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )
        self.ocr_engine_badge.setToolTip(status.detail)

    def _render_hotkey_status(self, res: HotkeyCheckResult) -> None:
        t = LIGHT_TOKENS
        if res.shortcut:
            self.hotkey_value_badge.setText(res.shortcut)

        style_map = {
            HotkeyStatus.ACTIVE: (t.success_soft, t.success),
            HotkeyStatus.CONFLICT: (t.danger_soft, t.danger),
            HotkeyStatus.INVALID: (t.warning_soft, t.warning),
            HotkeyStatus.ERROR: (t.danger_soft, t.danger),
            HotkeyStatus.UNSUPPORTED: (t.warning_soft, t.warning),
            HotkeyStatus.DISABLED: (t.bg_surface_subtle, t.text_secondary),
        }
        bg, fg = style_map.get(res.status, (t.bg_surface_subtle, t.text_secondary))
        self.hotkey_state_badge.setText(res.status.label)
        self.hotkey_state_badge.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border-radius: 5px; "
            "padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )
        self.hotkey_feedback_lbl.setText(res.message)

    def _render_recent_capture_section(self) -> None:
        settings = self.settings_service.get_settings()
        ctrl = self.quick_capture_controller
        last_at = ctrl.last_recognized_at if ctrl is not None else ""
        self.last_capture_time_lbl.setText(
            f"最近一次识别：{last_at}" if last_at else "最近一次识别：暂无"
        )
        self.clear_history_btn.setEnabled(
            ctrl is not None and bool(ctrl.history)
        )

        if not settings.quick_capture_history_enabled:
            if last_at:
                self.recent_capture_output.setPlainText(
                    f"[{last_at}] 已完成本地 OCR 识别（识别历史开关已关闭，不保留历史消息正文）。"
                )
            else:
                self.recent_capture_output.clear()
            return

        if ctrl is None or not ctrl.history:
            self.recent_capture_output.clear()
            return

        lines: list[str] = []
        for idx, res in enumerate(ctrl.history[:5], start=1):
            ts_short = res.captured_at[11:] if len(res.captured_at) >= 19 else res.captured_at
            if not res.ok:
                lines.append(f"[{ts_short}] 识别失败：{res.error}")
                continue
            low_note = f" · 低置信度 {res.low_confidence_count} 处" if res.low_confidence_count else ""
            lines.append(
                f"#{idx} [{ts_short}] 选区 {res.image_width}×{res.image_height}px · "
                f"{len(res.messages)} 条消息 · {res.elapsed_ms:.0f}ms{low_note}"
            )
            for msg in res.messages[:4]:
                sender = msg.sender if msg.sender is not None else "未知(null)"
                m_ts = msg.timestamp if msg.timestamp is not None else "--:--"
                dir_lbl = (
                    "未知" if msg.direction == MessageDirection.UNKNOWN else msg.direction.label
                )
                warn = " [低置信度]" if msg.is_low_confidence else ""
                lines.append(f"    • [{dir_lbl}] [{m_ts}] {sender}: {msg.content}{warn}")
        self.recent_capture_output.setPlainText("\n".join(lines))

    def _on_quick_capture_toggled(self, checked: bool) -> None:
        if self._syncing_ui or self.quick_capture_controller is None:
            return
        res = self.quick_capture_controller.set_enabled(checked)
        self._render_hotkey_status(res)

    def _on_capture_history_toggled(self, checked: bool) -> None:
        if self._syncing_ui or self.quick_capture_controller is None:
            return
        self.quick_capture_controller.set_history_enabled(checked)
        self._render_recent_capture_section()

    def _on_clear_capture_history(self) -> None:
        if self.quick_capture_controller is not None:
            self.quick_capture_controller.clear_history()

    def _on_edit_hotkey_clicked(self) -> None:
        if self.quick_capture_controller is None:
            return
        settings = self.settings_service.get_settings()
        dlg = HotkeyEditDialog(
            hotkey_manager=self.quick_capture_controller.hotkey_manager,
            current_shortcut=settings.quick_capture_hotkey or DEFAULT_CAPTURE_HOTKEY,
            parent=self,
        )
        if dlg.exec() == HotkeyEditDialog.DialogCode.Accepted:
            res = self.quick_capture_controller.update_hotkey(dlg.selected_shortcut)
            self._render_hotkey_status(res)
            if not res.ok:
                QMessageBox.warning(self, "快捷键设置失败", res.message)

    def _on_test_hotkey_clicked(self) -> None:
        if self.quick_capture_controller is None:
            return
        res = self.quick_capture_controller.test_current_hotkey()
        self._render_hotkey_status(res)
        if res.ok:
            QMessageBox.information(self, "快捷键测试通过", res.message)
        else:
            QMessageBox.warning(self, "检测到快捷键冲突或异常", res.message)

    def _on_start_capture_clicked(self) -> None:
        if self.quick_capture_controller is None:
            return
        self.quick_capture_controller.trigger_capture()

    def _on_quick_capture_completed(self, result: ScreenshotOcrResult) -> None:
        _ = result
        self._render_recent_capture_section()

    def _on_master_toggled(self, checked: bool) -> None:
        if self._syncing_ui:
            return
        self.monitor_manager.set_master_enabled(checked)

    def _on_app_toggled(self, app_key: str, checked: bool) -> None:
        if self._syncing_ui:
            return
        self.monitor_manager.set_app_enabled(app_key, checked)

    def _on_window_selected(self, app_key: str) -> None:
        if self._syncing_ui:
            return
        refs = self._cards[app_key]
        hwnd = refs.window_combo.currentData()
        text = refs.window_combo.currentText()
        title_hint = text.split(" [HWND:")[0] if hwnd is not None else ""
        self.monitor_manager.set_target_window(app_key, hwnd, title_hint=title_hint)

    def _on_connect_clicked(self, app_key: str) -> None:
        snap = self.monitor_manager.get_snapshot(app_key)
        if snap.connection_state == ConnectionState.CONNECTED:
            self.monitor_manager.disconnect_app(app_key)
            return
        refs = self._cards[app_key]
        hwnd = refs.window_combo.currentData()
        self.monitor_manager.connect_app_async(app_key, hwnd=hwnd)

    def _on_wechat_start_listen(self) -> None:
        refs = self._cards["wechat"]
        hwnd = refs.window_combo.currentData()
        refs.status_lbl.setText("正在连接并建立微信历史消息基线...")
        self.monitor_manager.start_listening("wechat", hwnd=hwnd)

    def _on_test_read_clicked(self, app_key: str) -> None:
        refs = self._cards[app_key]
        hwnd = refs.window_combo.currentData()
        refs.status_lbl.setText(
            "正在后台读取微信单窗口 OCR..." if app_key == "wechat" else "正在后台读取 UIA..."
        )
        self.monitor_manager.test_read_app_async(app_key, hwnd=hwnd)

    def _on_snapshot_updated(self, app_key: str, snap: AppMonitorSnapshot) -> None:
        self._render_snapshot(app_key, snap)

    def _render_snapshot(self, app_key: str, snap: AppMonitorSnapshot) -> None:
        refs = self._cards.get(app_key)
        if refs is None:
            return
        t = LIGHT_TOKENS
        self._syncing_ui = True
        try:
            refs.switch.setChecked(snap.enabled)

            if snap.is_running:
                refs.run_badge.setText(f"运行中 ({len(snap.processes)})")
                refs.run_badge.setStyleSheet(
                    f"background-color: {t.success_soft}; color: {t.success}; "
                    "border-radius: 5px; padding: 2px 7px; font-size: 11px; font-weight: 600;"
                )
            else:
                refs.run_badge.setText("未运行")
                refs.run_badge.setStyleSheet(
                    f"background-color: {t.bg_surface_subtle}; color: {t.text_muted}; "
                    "border-radius: 5px; padding: 2px 7px; font-size: 11px; font-weight: 500;"
                )

            refs.window_combo.blockSignals(True)
            refs.window_combo.clear()
            if not snap.windows:
                refs.window_combo.addItem("未发现可用顶层窗口", None)
            else:
                selected_idx = 0
                for idx, w in enumerate(snap.windows):
                    refs.window_combo.addItem(w.display_label, w.hwnd)
                    if snap.selected_hwnd == w.hwnd:
                        selected_idx = idx
                refs.window_combo.setCurrentIndex(selected_idx)
            refs.window_combo.blockSignals(False)

            conn_styles = {
                ConnectionState.LISTENING: (t.success_soft, t.success),
                ConnectionState.CONNECTED: (t.info_soft, t.info),
                ConnectionState.FAILED: (t.danger_soft, t.danger),
                ConnectionState.PAUSED: (t.warning_soft, t.warning),
                ConnectionState.DISCONNECTED: (t.bg_surface_subtle, t.text_secondary),
            }
            c_bg, c_fg = conn_styles[snap.connection_state]
            refs.conn_badge.setText(f"状态：{snap.connection_state.label}")
            refs.conn_badge.setStyleSheet(
                f"background-color: {c_bg}; color: {c_fg}; border-radius: 5px; "
                "padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )

            uia_styles = {
                UIACapabilityLevel.FULL: (t.success_soft, t.success),
                UIACapabilityLevel.OCR_READY: (t.success_soft, t.success),
                UIACapabilityLevel.PARTIAL: (t.warning_soft, t.warning),
                UIACapabilityLevel.NEEDS_OCR: (t.accent_soft, t.accent_text),
                UIACapabilityLevel.INACCESSIBLE: (t.danger_soft, t.danger),
                UIACapabilityLevel.UNTESTED: (t.bg_surface_subtle, t.text_secondary),
            }
            u_bg, u_fg = uia_styles[snap.uia_capability]
            channel_prefix = "OCR" if snap.capture_channel == "printwindow_ocr" else "UIA"
            refs.uia_badge.setText(f"{channel_prefix}：{snap.uia_capability.label}")
            refs.uia_badge.setStyleSheet(
                f"background-color: {u_bg}; color: {u_fg}; border-radius: 5px; "
                "padding: 2px 8px; font-size: 11px; font-weight: 500;"
            )

            checked_short = (
                snap.last_checked_at[11:]
                if len(snap.last_checked_at) >= 19
                else (snap.last_checked_at or "未检测")
            )
            refs.checked_time_lbl.setText(f"最近检测：{checked_short}")
            refs.status_lbl.setText(snap.status_message)
            refs.status_lbl.setToolTip(snap.status_message)

            if app_key == "wechat" and refs.listen_btn and refs.pause_btn and refs.stop_btn:
                is_listening = snap.is_listening
                is_paused = snap.connection_state == ConnectionState.PAUSED
                is_active = is_listening or is_paused or snap.connection_state == ConnectionState.CONNECTED
                refs.listen_btn.setText("恢复监听" if is_paused else "开始监听")
                refs.listen_btn.setEnabled(not is_listening)
                refs.pause_btn.setEnabled(is_listening)
                refs.stop_btn.setEnabled(is_active)
            else:
                is_conn = snap.connection_state == ConnectionState.CONNECTED
                refs.connect_btn.setText("断开" if is_conn else "连接")
                refs.connect_btn.setObjectName("DangerButton" if is_conn else "")
                refs.connect_btn.style().unpolish(refs.connect_btn)
                refs.connect_btn.style().polish(refs.connect_btn)
        finally:
            self._syncing_ui = False

    def _on_read_test_completed(self, app_key: str, result: AdapterReadResult) -> None:
        _ = app_key
        channel_name = (
            "单窗口 PrintWindow + 局部 RapidOCR"
            if result.capture_channel == "printwindow_ocr"
            else "Windows UIA"
        )
        lines: list[str] = [
            f"[{result.checked_at}] {result.app_name} 单次测试读取 | 通道：{channel_name} "
            f"| HWND={result.hwnd} | 会话：{result.conversation_title or result.window_title or '-'} "
            f"| 耗时：{result.elapsed_ms:.0f}ms",
        ]
        if not result.success:
            lines.append(f"状态：受限/失败 — {result.error}")
            for note in result.capability.notes:
                lines.append(f"说明：{note}")
        else:
            cap = result.capability
            lines.append(
                f"状态：完成 | 能力：{cap.level.label} | 可见消息：{len(result.messages)} 条"
            )
            lines.append(
                "字段支持："
                f"连接={'是' if cap.can_connect else '否'} / "
                f"消息正文={'是' if cap.can_read_message_text else '否'} / "
                f"方向区分={'是' if cap.can_distinguish_bubble else '否'} / "
                f"发送人={'是' if cap.can_identify_sender else '否'} / "
                f"时间={'是' if cap.can_identify_timestamp else '否'}"
            )
            if cap.missing_fields:
                lines.append(f"缺失字段：{', '.join(cap.missing_fields)}")
            for note in cap.notes:
                lines.append(f"说明：{note}")
            if result.messages:
                lines.append("--- 本地可见消息（仅调试展示，不自动入库、不写普通日志） ---")
                for idx, msg in enumerate(result.messages[:12], start=1):
                    ts = msg.timestamp or "--:--"
                    sender = msg.sender or "未知发送人"
                    lines.append(
                        f"{idx}. [{msg.direction.label}] [{ts}] {sender}: {msg.content}  ({msg.confidence_note})"
                    )

        self.diag_output.setPlainText("\n".join(lines))

    def _on_incremental_poll_completed(
        self, app_key: str, res: IncrementalPollResult
    ) -> None:
        _ = app_key
        ts_short = res.checked_at[11:] if len(res.checked_at) >= 19 else res.checked_at
        if res.error:
            self.diag_output.appendPlainText(f"[{ts_short}] [监听提示] {res.error}")
            return
        if res.is_baseline:
            self.diag_output.appendPlainText(
                f"[{ts_short}] [历史基线] 会话「{res.conversation_title or '-'}」已记录 {res.baseline_count} 条历史消息，后续仅上报新增消息。"
            )
            return
        if res.skipped_unchanged:
            return
        if res.new_messages:
            self.diag_output.appendPlainText(
                f"[{ts_short}] [新增消息 +{len(res.new_messages)}] 会话「{res.conversation_title or '-'}」（{res.elapsed_ms:.0f}ms）"
            )
            for msg in res.new_messages:
                t_str = msg.timestamp or "--:--"
                sender = msg.sender or "未知发送人"
                self.diag_output.appendPlainText(
                    f"    • [{msg.direction.label}] [{t_str}] {sender}: {msg.content}"
                )

    def _clear_diagnostic_output(self) -> None:
        self.diag_output.clear()
