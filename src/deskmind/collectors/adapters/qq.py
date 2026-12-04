"""QQ / TIM 桌面端监控适配器（兼容 QQNT Electron 与传统 QQ/TIM）。"""

from deskmind.collectors.adapters.base_adapter import BaseChatAdapter
from deskmind.collectors.models import UITreeInspection, WindowInfo


class QQAdapter(BaseChatAdapter):
    """QQ / TIM 桌面端只读监控适配器。"""

    app_key = "qq"
    app_name = "QQ"
    primary_process_names = {"QQ.exe", "TIM.exe"}
    preferred_window_classes = {"Chrome_WidgetWin_1", "TXGuiFoundation"}
    excluded_window_classes = {"TXMenuWindow", "TXFloatingWnd"}
    chat_list_keywords = ("会话", "最近消息", "联系人", "recent", "contact", "session")
    message_area_keywords = ("消息", "聊天记录", "message", "msg-list", "chat-msg")
    extra_ui_noise = frozenset({"QQ", "TIM", "QQ频道", "空间", "文件管理器"})

    def _client_specific_notes(
        self,
        win_info: WindowInfo,
        inspection: UITreeInspection,
        has_msg_area: bool,
    ) -> list[str]:
        notes: list[str] = []
        if win_info.class_name == "Chrome_WidgetWin_1" and not has_msg_area:
            notes.append(
                "检测到 QQNT Chromium/Electron 窗口。当客户端未启用无障碍子树或消息气泡为自定义绘制时，需通过局部 OCR 补全消息、发送人与时间。"
            )
        return notes
