"""基于真实 Windows 原生窗口的 pywin32 + pywinauto (UIA) 端到端链路实测。"""

import os
import threading
from typing import Any

from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from deskmind.collectors.adapters.base_adapter import BaseChatAdapter
from deskmind.collectors.models import UIACapabilityLevel
from deskmind.collectors.win32_utils import get_window_info


class _LocalMockChatWindow(QWidget):
    """在当前桌面创建一个包含会话列表、消息区和按钮的原生 Windows Qt 窗口。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DeskMind UIA 链路验证窗口")
        self.resize(760, 480)

        root = QHBoxLayout(self)

        self.chat_list = QListWidget(self)
        self.chat_list.setAccessibleName("会话")
        self.chat_list.setObjectName("session_list")
        self.chat_list.addItems(["张三 (不应误判为消息)", "产品研发群"])

        right = QVBoxLayout()
        self.msg_list = QListWidget(self)
        self.msg_list.setAccessibleName("消息")
        self.msg_list.setObjectName("message_list")
        self.msg_list.addItems(
            [
                "16:20",
                "王工: 请帮忙确认一下第二阶段接口文档",
                "李敏: 好的，我半小时内发给你",
            ]
        )

        self.send_btn = QPushButton("发送(S)", self)
        right.addWidget(self.msg_list, 1)
        right.addWidget(self.send_btn)

        root.addWidget(self.chat_list, 1)
        root.addLayout(right, 2)


class _SelfProcessAdapter(BaseChatAdapter):
    """指向当前测试进程，用于验证真实 pywin32 + pywinauto UIA 读写链路。"""

    app_key = "uia_probe"
    app_name = "UIA 原生窗口测试"
    primary_process_names = {"python.exe"}


def _run_off_main_thread(qt_app: QApplication, fn) -> Any:
    """在独立工作线程执行 UIA 调用，同时主线程保持事件循环响应 WM_GETOBJECT。"""
    box: dict[str, Any] = {}
    done = threading.Event()

    def _worker() -> None:
        try:
            box["result"] = fn()
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc
        finally:
            done.set()

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    while not done.is_set():
        qt_app.processEvents()
        done.wait(0.02)
    thread.join(timeout=2.0)
    if "error" in box:
        raise box["error"]
    return box.get("result")


def test_real_pywin32_and_pywinauto_uia_pipeline() -> None:
    """在当前 Windows 桌面真实执行 Win32 句柄检测、UIA 连接、控件树采样与消息读取。"""
    qt_app = QApplication.instance() or QApplication(["deskmind-uia-live"])
    window = _LocalMockChatWindow()
    window.show()
    for _ in range(6):
        qt_app.processEvents()

    hwnd = int(window.winId())
    adapter = _SelfProcessAdapter()

    try:
        # 1. pywin32 单窗口句柄元信息检测
        win_info = get_window_info(hwnd, process_name="python.exe")
        assert win_info is not None
        assert win_info.pid == os.getpid()
        assert win_info.title == "DeskMind UIA 链路验证窗口"
        assert win_info.is_accessible is True

        # 2. pywinauto UIA 真实连接与控件树读取（后台线程 + COM 作用域）
        connected = _run_off_main_thread(qt_app, lambda: adapter.connect(hwnd=hwnd))
        assert connected.hwnd == hwnd

        tree = _run_off_main_thread(
            qt_app, lambda: adapter.inspect_ui_tree(max_depth=5, max_nodes=120)
        )
        assert tree.success is True
        assert tree.node_count > 3
        assert tree.has_chat_list is True
        assert tree.has_message_area is True

        # 3. 消息区读取（必须排除窗口标题、发送按钮和左侧联系人列表）
        read_res = _run_off_main_thread(
            qt_app, lambda: adapter.read_visible_messages(limit=20)
        )
        assert read_res.success is True
        contents = [m.content for m in read_res.messages]
        assert "请帮忙确认一下第二阶段接口文档" in contents
        assert "好的，我半小时内发给你" in contents
        assert all("不应误判为消息" not in c for c in contents)
        assert "发送(S)" not in contents
        assert "DeskMind UIA 链路验证窗口" not in contents
        assert read_res.capability.can_identify_sender is True
        assert read_res.capability.can_identify_timestamp is True
        assert read_res.capability.level == UIACapabilityLevel.FULL

        # 4. 健康检查正常
        health = _run_off_main_thread(qt_app, adapter.health_check)
        assert health.healthy is True
        assert health.window_alive is True
    finally:
        window.close()
        qt_app.processEvents()

    # 5. 窗口关闭后健康检查应安全检测并自动断开，不抛未捕获异常
    window.destroy()
    qt_app.processEvents()
    after_close = _run_off_main_thread(qt_app, adapter.health_check)
    assert after_close.window_alive is False
    assert after_close.connected is False
