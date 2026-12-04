"""钉钉桌面端监控适配器（兼容 DingTalk.exe 主客户端并排除纯文档进程）。"""

from deskmind.collectors.adapters.base_adapter import BaseChatAdapter
from deskmind.collectors.models import UITreeInspection, WindowInfo


class DingTalkAdapter(BaseChatAdapter):
    """钉钉桌面端只读监控适配器。"""

    app_key = "dingtalk"
    app_name = "钉钉"
    primary_process_names = {"DingTalk.exe"}
    auxiliary_process_names = {"DingTalkDoc.exe"}
    preferred_window_classes = {
        "StandardFrame_DingTalk",
        "DingTalkChatWnd",
        "Chrome_WidgetWin_1",
    }
    excluded_window_classes = {"ToastWnd", "ShadowWnd"}
    chat_list_keywords = ("会话", "消息列表", "最近联系", "session", "conversation")
    message_area_keywords = ("消息", "聊天", "message", "msg_list", "chat-content")
    extra_ui_noise = frozenset({"钉钉", "DingTalk", "工作台", "协作", "钉盘", "钉闪会", "审批", "考勤打卡"})

    def _client_specific_notes(
        self,
        win_info: WindowInfo,
        inspection: UITreeInspection,
        has_msg_area: bool,
    ) -> list[str]:
        notes: list[str] = []
        if not has_msg_area and inspection.node_count <= 10:
            notes.append(
                "钉钉部分聊天面板采用内置 CEF/Chromium 渲染；若未暴露标准 UIA 消息树，后续 2.2 阶段需结合指定窗口截图与 RapidOCR 提取消息。"
            )
        return notes
