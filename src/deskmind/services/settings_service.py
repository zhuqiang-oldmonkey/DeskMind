"""系统与预留模块配置服务。"""

from loguru import logger

from deskmind.core.events import AppEventBus
from deskmind.models.settings import AppSettings
from deskmind.repositories.settings_repository import SettingsRepository


def _to_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


class SettingsService:
    """负责应用设置的读取、校验与持久化。"""

    def __init__(
        self,
        settings_repo: SettingsRepository,
        event_bus: AppEventBus | None = None,
    ) -> None:
        self.settings_repo = settings_repo
        self.event_bus = event_bus

    def get_settings(self) -> AppSettings:
        """读取持久化设置，缺失键使用默认值。"""
        raw = self.settings_repo.get_all()
        defaults = AppSettings()
        return AppSettings(
            monitor_enabled=_to_bool(
                raw.get("monitor_enabled"), defaults.monitor_enabled
            ),
            monitor_wechat=_to_bool(
                raw.get("monitor_wechat"), defaults.monitor_wechat
            ),
            monitor_qq=_to_bool(raw.get("monitor_qq"), defaults.monitor_qq),
            monitor_dingtalk=_to_bool(
                raw.get("monitor_dingtalk"), defaults.monitor_dingtalk
            ),
            monitor_feishu=_to_bool(
                raw.get("monitor_feishu"), defaults.monitor_feishu
            ),
            monitor_wechat_window=raw.get(
                "monitor_wechat_window", defaults.monitor_wechat_window
            ),
            monitor_qq_window=raw.get(
                "monitor_qq_window", defaults.monitor_qq_window
            ),
            monitor_dingtalk_window=raw.get(
                "monitor_dingtalk_window", defaults.monitor_dingtalk_window
            ),
            monitor_feishu_window=raw.get(
                "monitor_feishu_window", defaults.monitor_feishu_window
            ),
            wechat_roi_json=raw.get("wechat_roi_json", defaults.wechat_roi_json),
            ai_provider=raw.get("ai_provider", defaults.ai_provider),
            gemini_api_key=raw.get("gemini_api_key", defaults.gemini_api_key),
            gemini_model=raw.get("gemini_model", defaults.gemini_model),
            ollama_base_url=raw.get("ollama_base_url", defaults.ollama_base_url),
            ollama_model=raw.get("ollama_model", defaults.ollama_model),
            quick_capture_enabled=_to_bool(
                raw.get("quick_capture_enabled"), defaults.quick_capture_enabled
            ),
            quick_capture_hotkey=raw.get(
                "quick_capture_hotkey", defaults.quick_capture_hotkey
            ),
            quick_capture_history_enabled=_to_bool(
                raw.get("quick_capture_history_enabled"),
                defaults.quick_capture_history_enabled,
            ),
            auto_start=_to_bool(raw.get("auto_start"), defaults.auto_start),
            note_default_on_top=_to_bool(
                raw.get("note_default_on_top"), defaults.note_default_on_top
            ),
            minimize_to_tray=_to_bool(
                raw.get("minimize_to_tray"), defaults.minimize_to_tray
            ),
        )

    def save_settings(self, settings: AppSettings) -> AppSettings:
        """持久化应用设置并广播 settings_changed 信号。"""
        payload = {
            "monitor_enabled": str(settings.monitor_enabled).lower(),
            "monitor_wechat": str(settings.monitor_wechat).lower(),
            "monitor_qq": str(settings.monitor_qq).lower(),
            "monitor_dingtalk": str(settings.monitor_dingtalk).lower(),
            "monitor_feishu": str(settings.monitor_feishu).lower(),
            "monitor_wechat_window": settings.monitor_wechat_window,
            "monitor_qq_window": settings.monitor_qq_window,
            "monitor_dingtalk_window": settings.monitor_dingtalk_window,
            "monitor_feishu_window": settings.monitor_feishu_window,
            "wechat_roi_json": settings.wechat_roi_json,
            "ai_provider": settings.ai_provider,
            "gemini_api_key": settings.gemini_api_key,
            "gemini_model": settings.gemini_model,
            "ollama_base_url": settings.ollama_base_url,
            "ollama_model": settings.ollama_model,
            "quick_capture_enabled": str(settings.quick_capture_enabled).lower(),
            "quick_capture_hotkey": settings.quick_capture_hotkey,
            "quick_capture_history_enabled": str(
                settings.quick_capture_history_enabled
            ).lower(),
            "auto_start": str(settings.auto_start).lower(),
            "note_default_on_top": str(settings.note_default_on_top).lower(),
            "minimize_to_tray": str(settings.minimize_to_tray).lower(),
        }
        self.settings_repo.set_many(payload)
        logger.info("系统设置已保存")
        if self.event_bus is not None:
            self.event_bus.settings_changed.emit()
        return self.get_settings()
