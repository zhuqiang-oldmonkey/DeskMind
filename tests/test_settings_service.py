"""SettingsService 单元测试。"""

from deskmind.models.settings import AppSettings
from deskmind.services.settings_service import SettingsService


def test_settings_defaults_and_persistence(settings_service: SettingsService) -> None:
    """验证默认设置读取以及修改后的持久化保存。"""
    defaults = settings_service.get_settings()
    assert defaults.monitor_enabled is False
    assert defaults.ai_provider == "none"
    assert defaults.note_default_on_top is True
    assert defaults.minimize_to_tray is True

    updated = AppSettings(
        monitor_enabled=True,
        monitor_wechat=True,
        ai_provider="gemini",
        gemini_model="gemini-2.5-flash",
        auto_start=True,
        note_default_on_top=False,
        minimize_to_tray=False,
    )
    saved = settings_service.save_settings(updated)
    assert saved.monitor_enabled is True
    assert saved.monitor_wechat is True
    assert saved.ai_provider == "gemini"
    assert saved.gemini_model == "gemini-2.5-flash"
    assert saved.auto_start is True
    assert saved.note_default_on_top is False
    assert saved.minimize_to_tray is False
