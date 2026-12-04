"""聊天软件适配器与 MonitorManager 单元测试（含隐私、防误判与独立故障隔离验证）。"""

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from deskmind.collectors.adapters import (
    BaseChatAdapter,
    DingTalkAdapter,
    FeishuAdapter,
    QQAdapter,
    WeChatAdapter,
)
from deskmind.collectors.manager import MonitorManager
from deskmind.collectors.models import (
    AdapterReadResult,
    ConnectionState,
    HealthCheckResult,
    ProcessInfo,
    UIACapabilityLevel,
    UIACapabilityReport,
    UITreeInspection,
    UITreeNode,
    VisibleMessage,
    WindowInfo,
)
from deskmind.services.settings_service import SettingsService
from deskmind.utils.datetime_utils import now_str


def _qapp() -> QApplication:
    app = QApplication.instance() or QApplication(["deskmind-collector-test"])
    return app


def test_adapter_excludes_window_title_contacts_and_chrome_noise() -> None:
    """严禁将窗口标题、左侧联系人列表或按钮文案误识别为聊天消息。"""
    adapter = WeChatAdapter()
    win = WindowInfo(
        hwnd=1001,
        pid=2001,
        process_name="Weixin.exe",
        title="研发架构群",
        class_name="WeChatMainWndForPC",
        is_visible=True,
        rect=(0, 0, 1000, 700),
        is_accessible=True,
    )
    inspection = UITreeInspection(
        hwnd=1001,
        success=True,
        node_count=10,
        has_chat_list=True,
        has_message_area=True,
        sample_nodes=[
            UITreeNode(depth=0, control_type="Window", name="研发架构群", rect=(0, 0, 1000, 700)),
            UITreeNode(depth=1, control_type="List", name="会话", rect=(60, 50, 320, 680)),
            UITreeNode(depth=2, control_type="ListItem", name="张三 明天开会", rect=(65, 60, 310, 110)),
            UITreeNode(depth=2, control_type="ListItem", name="产品经理群", rect=(65, 115, 310, 165)),
            UITreeNode(depth=1, control_type="List", name="消息", rect=(330, 50, 990, 560)),
            UITreeNode(depth=2, control_type="ListItem", name="研发架构群", rect=(340, 60, 600, 90)),
            UITreeNode(depth=2, control_type="ListItem", name="发送(S)", rect=(340, 95, 500, 120)),
            UITreeNode(depth=2, control_type="ListItem", name="14:35", rect=(600, 125, 680, 145)),
            UITreeNode(
                depth=2,
                control_type="ListItem",
                name="陈工: 请在今晚前把第二阶段适配器代码提交审查",
                rect=(350, 155, 860, 200),
            ),
        ],
    )

    messages, cap = adapter._extract_messages_and_capability(win, inspection, limit=20)

    assert len(messages) == 1
    assert messages[0].sender == "陈工"
    assert messages[0].timestamp == "14:35"
    assert messages[0].content == "请在今晚前把第二阶段适配器代码提交审查"
    assert cap.can_identify_chat_list is True
    assert cap.can_identify_active_chat is True
    assert cap.can_read_message_text is True
    assert cap.can_identify_sender is True
    assert cap.can_identify_timestamp is True
    assert cap.level == UIACapabilityLevel.FULL
    assert cap.needs_ocr_fallback is False


def test_opaque_tree_marks_needs_ocr_and_reports_missing_fields() -> None:
    """当 UIA 未暴露消息区时必须诚实标记缺失字段并建议 OCR，绝不伪造消息。"""
    for adapter in (WeChatAdapter(), QQAdapter(), DingTalkAdapter(), FeishuAdapter()):
        win = WindowInfo(
            hwnd=9001,
            pid=3001,
            process_name="Weixin.exe",
            title=adapter.app_name,
            class_name="Chrome_WidgetWin_1",
            is_visible=True,
            rect=(0, 0, 960, 640),
            is_accessible=True,
        )
        inspection = UITreeInspection(
            hwnd=9001,
            success=True,
            node_count=1,
            sample_nodes=[
                UITreeNode(depth=0, control_type="Window", name=adapter.app_name, rect=(0, 0, 960, 640))
            ],
        )
        messages, cap = adapter._extract_messages_and_capability(win, inspection, limit=20)
        assert messages == []
        assert cap.can_read_message_text is False
        assert cap.needs_ocr_fallback is True
        assert cap.level == UIACapabilityLevel.NEEDS_OCR
        assert "消息正文" in cap.missing_fields


class _FakeAdapter(BaseChatAdapter):
    """用于测试 MonitorManager 独立启停与故障隔离的假适配器。"""

    def __init__(self, key: str, name: str, should_fail: bool = False) -> None:
        super().__init__()
        self.app_key = key
        self.app_name = name
        self.should_fail = should_fail

    def detect_process(self) -> list[ProcessInfo]:
        return [ProcessInfo(pid=1000, name=f"{self.app_key}.exe")]

    def find_windows(self, include_hidden: bool = False) -> list[WindowInfo]:
        return [
            WindowInfo(
                hwnd=5001,
                pid=1000,
                process_name=f"{self.app_key}.exe",
                title=f"{self.app_name}主窗口",
                is_visible=True,
                rect=(0, 0, 900, 600),
                is_accessible=True,
            )
        ]

    def connect(self, hwnd: int | None = None) -> WindowInfo:
        if self.should_fail:
            raise RuntimeError("模拟权限不足或窗口无响应")
        win = self.find_windows()[0]
        self._connected_hwnd = hwnd or win.hwnd
        self._connected_window = win
        return win

    def read_visible_messages(self, limit: int = 30, **kwargs) -> AdapterReadResult:
        return AdapterReadResult(
            app_key=self.app_key,
            app_name=self.app_name,
            hwnd=self._connected_hwnd,
            window_title=f"{self.app_name}主窗口",
            checked_at=now_str(),
            success=True,
            messages=[VisibleMessage(content="测试消息", sender="测试人", timestamp="10:00")],
            capability=UIACapabilityReport(
                can_connect=True,
                can_read_tree=True,
                can_read_message_text=True,
                can_identify_sender=True,
                can_identify_timestamp=True,
                level=UIACapabilityLevel.FULL,
            ),
        )

    def health_check(self) -> HealthCheckResult:
        return HealthCheckResult(
            app_key=self.app_key,
            checked_at=now_str(),
            process_running=True,
            window_alive=self._connected_hwnd is not None,
            connected=self._connected_hwnd is not None,
            healthy=True,
            message="正常",
        )


def test_monitor_manager_isolates_failure_and_supports_independent_control(
    settings_service: SettingsService,
) -> None:
    """一个软件连接失败绝不影响其他软件的独立连接与断开。"""
    qt_app = _qapp()
    fake_adapters = {
        "wechat": _FakeAdapter("wechat", "微信 PC", should_fail=True),
        "dingtalk": _FakeAdapter("dingtalk", "钉钉", should_fail=False),
        "qq": _FakeAdapter("qq", "QQ", should_fail=False),
        "feishu": _FakeAdapter("feishu", "飞书", should_fail=False),
    }
    manager = MonitorManager(settings_service, adapters=fake_adapters)
    try:
        manager.set_master_enabled(True)
        manager.set_app_enabled("wechat", True)
        manager.set_app_enabled("dingtalk", True)

        # 同时发起连接：微信失败、钉钉成功，互不影响
        manager.connect_app_async("wechat", hwnd=5001)
        manager.connect_app_async("dingtalk", hwnd=5001)

        QThreadPool.globalInstance().waitForDone(3000)
        for _ in range(5):
            qt_app.processEvents()

        assert manager.get_snapshot("wechat").connection_state == ConnectionState.FAILED
        assert manager.get_snapshot("dingtalk").connection_state == ConnectionState.CONNECTED

        # 独立断开钉钉不影响其他软件开关状态
        manager.disconnect_app("dingtalk")
        assert manager.get_snapshot("dingtalk").connection_state == ConnectionState.DISCONNECTED
        assert manager.get_snapshot("qq").enabled is False

        # 验证指数退避计算
        assert manager._compute_next_backoff(0) == manager.BASE_HEALTH_INTERVAL_SEC
        assert manager._compute_next_backoff(1) == 15.0
        assert manager._compute_next_backoff(2) == 30.0
        assert manager._compute_next_backoff(5) == 60.0
    finally:
        manager.shutdown()
