"""聊天软件适配器包。"""

from deskmind.collectors.adapters.base_adapter import BaseChatAdapter
from deskmind.collectors.adapters.dingtalk import DingTalkAdapter
from deskmind.collectors.adapters.feishu import FeishuAdapter
from deskmind.collectors.adapters.qq import QQAdapter
from deskmind.collectors.adapters.wechat import WeChatAdapter

__all__ = [
    "BaseChatAdapter",
    "DingTalkAdapter",
    "FeishuAdapter",
    "QQAdapter",
    "WeChatAdapter",
]
