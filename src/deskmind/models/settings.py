"""应用设置 Pydantic 数据模型（包含第一阶段可用设置与第二阶段预留配置）。"""

from pydantic import BaseModel, Field


class AppSettings(BaseModel):
    """系统设置与预留模块配置模型。"""

    # 软件监控配置（指定软件 + 目标窗口标题偏好）
    monitor_enabled: bool = False
    monitor_wechat: bool = False
    monitor_qq: bool = False
    monitor_dingtalk: bool = False
    monitor_feishu: bool = False
    monitor_wechat_window: str = ""
    monitor_qq_window: str = ""
    monitor_dingtalk_window: str = ""
    monitor_feishu_window: str = ""
    wechat_roi_json: str = ""

    # AI 模型预留配置（第一阶段仅保存配置入口，不发起请求）
    ai_provider: str = Field(default="none")
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"

    # 快捷截图识别配置（全局快捷键 + 局部内存截图 + 本地 RapidOCR）
    quick_capture_enabled: bool = True
    quick_capture_hotkey: str = "Ctrl+Alt+Q"
    quick_capture_history_enabled: bool = False

    # 常规系统设置
    auto_start: bool = False
    note_default_on_top: bool = True
    minimize_to_tray: bool = True
