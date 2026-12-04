"""飞书 / Lark 桌面端监控适配器。"""

from deskmind.collectors.adapters.base_adapter import BaseChatAdapter
from deskmind.collectors.models import UITreeInspection, WindowInfo


class FeishuAdapter(BaseChatAdapter):
    """飞书桌面端只读监控适配器。"""

    app_key = "feishu"
    app_name = "飞书"
    primary_process_names = {"Feishu.exe", "Lark.exe"}
    preferred_window_classes = {"Chrome_WidgetWin_1"}
    excluded_window_classes = {"Chrome_WidgetWin_0"}
    chat_list_keywords = ("会话", "feed-list", "chat-list", "消息列表", "导航")
    message_area_keywords = ("消息", "message-list", "chat-message", "feed-message", "正文")
    extra_ui_noise = frozenset({"飞书", "Feishu", "Lark", "云文档", "任务", "日历", "视频会议", "知识库"})

    def _client_specific_notes(
        self,
        win_info: WindowInfo,
        inspection: UITreeInspection,
        has_msg_area: bool,
    ) -> list[str]:
        notes: list[str] = []
        if win_info.class_name == "Chrome_WidgetWin_1" and not has_msg_area:
            notes.append(
                "飞书采用 Electron/Chromium 架构；若未触发无障碍树渲染或仅暴露外层 Document 容器，建议在 2.2 阶段启用指定窗口 OCR 备用通道。"
            )
        return notes
